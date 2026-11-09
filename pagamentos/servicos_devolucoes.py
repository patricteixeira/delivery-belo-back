"""Devolução Pix pelo provedor, com autorização persistida e chave estável."""

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from kombu.exceptions import OperationalError

from auditoria.servicos import registrar_evento
from pedidos.models import EventoPedido, Pedido

from .gateway import obter_gateway
from .models import DevolucaoPix, EstadoPagamento, Pagamento
from .pagbank import GatewayPagBank, identificador_pagbank


def enfileirar_devolucao_pix(devolucao_id):
    from .tarefas import executar_devolucao

    try:
        executar_devolucao.delay(devolucao_id)
    except OperationalError:
        # A autorização já está gravada. A varredura recupera uma fila indisponível.
        return


@transaction.atomic
def executar_devolucao_pix(devolucao_id):
    # Fronteira global explícita do worker: o id persistido resolve a unidade.
    referencia = DevolucaoPix.objetos.sem_escopo().get(pk=devolucao_id)
    unidade = referencia.unidade_id
    pedido = (
        Pedido.objetos.por_unidade(unidade)
        .select_for_update()
        .get(pk=referencia.pedido_id)
    )
    pagamento = (
        Pagamento.objetos.por_unidade(unidade)
        .select_for_update()
        .get(pk=referencia.pagamento_id)
    )
    devolucao = (
        DevolucaoPix.objetos.por_unidade(unidade)
        .select_for_update()
        .select_related("ajuste__ator", "unidade")
        .get(pk=devolucao_id)
    )
    if devolucao.estado == "concluida":
        return
    if (
        pagamento.estado != EstadoPagamento.APROVADO
        or pagamento.valor_devolvido + devolucao.valor > pagamento.valor
    ):
        raise ValueError("O pagamento não possui saldo autorizado para esta devolução.")
    referencia_gateway = _devolver(pagamento, devolucao)
    pagamento.valor_devolvido += devolucao.valor
    if pagamento.valor_devolvido == pagamento.valor:
        pagamento.estado = EstadoPagamento.ESTORNADO
        pagamento.estornado_em = timezone.now()
    pagamento.save(
        update_fields=["valor_devolvido", "estado", "estornado_em", "atualizado_em"]
    )
    devolucao.estado = "concluida"
    devolucao.referencia_gateway = referencia_gateway
    devolucao.concluida_em = timezone.now()
    devolucao.save(
        update_fields=["estado", "referencia_gateway", "concluida_em", "atualizado_em"]
    )
    EventoPedido.objects.create(
        pedido=pedido,
        ator=devolucao.ajuste.ator,
        tipo="devolucao_pix_realizada",
        de_estado=pedido.estado,
        para_estado=pedido.estado,
        detalhes={
            "motivo": devolucao.ajuste.motivo,
            "valor": str(devolucao.valor),
            "devolucao_id": devolucao.id,
        },
    )
    if devolucao.unidade.slug == "bh":
        registrar_evento(
            unidade=devolucao.unidade,
            usuario=devolucao.ajuste.ator,
            acao="devolucao_pix",
            recurso="pagamentos",
            recurso_id=pagamento.id,
            caminho="servico:executar_devolucao_pix",
            antes={"devolucao_id": devolucao.id, "estado": "pendente"},
            depois={
                "devolucao_id": devolucao.id,
                "estado": "concluida",
                "valor": str(devolucao.valor),
            },
        )


def _devolver(pagamento, devolucao):
    identificador = pagamento.identificador_gateway
    chave = str(devolucao.chave)
    if identificador_pagbank(identificador):
        return GatewayPagBank().devolver(
            pagamento, devolucao.valor, chave_idempotencia=chave
        )
    gateway = (
        obter_gateway(identificador)
        if settings.GATEWAY_PIX == "pagbank"
        else obter_gateway()
    )
    return gateway.devolver_pix(
        identificador, devolucao.valor, chave_idempotencia=chave
    )


def recuperar_devolucoes_pendentes():
    # Varredura global deliberada; cada execução volta ao escopo da autorização.
    ids = (
        DevolucaoPix.objetos.sem_escopo()
        .filter(
            estado="pendente",
            criado_em__lt=timezone.now() - timezone.timedelta(minutes=5),
        )
        .values_list("id", flat=True)
    )
    for codigo in ids:
        enfileirar_devolucao_pix(codigo)
