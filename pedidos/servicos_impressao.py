"""Fila durável da primeira comanda; o navegador não comprova saída física."""

from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    ComandaImpressao,
    EstacaoImpressao,
    EstadoPedido,
    EventoPedido,
    Pedido,
)
from .servicos import (
    PAPEIS_QUE_CANCELAM,
    _alterar_estado_e_registrar_evento,
    _validar_permissao_operacional,
    consultar_pedido_historico,
)

PRAZO_RESERVA = timedelta(minutes=2)


class ImpressaoIndisponivel(ValueError):
    pass


def enfileirar_comanda(pedido):
    ComandaImpressao.objetos.por_unidade(pedido.unidade_id).get_or_create(
        pedido=pedido, defaults={"unidade_id": pedido.unidade_id}
    )


def _comandas_aptas():
    return Q(pedido__estado=EstadoPedido.CONFIRMADO) | Q(
        revisao__gt=1,
        pedido__estado__in=(
            EstadoPedido.EM_PREPARO,
            EstadoPedido.PRONTO,
            EstadoPedido.CANCELADO,
        ),
    )


def enfileirar_correcao_comanda(pedido):
    pedido.unidade.refresh_from_db(fields=["impressao_automatica"])
    if not pedido.unidade.impressao_automatica or not pedido.aceito_em:
        return
    enfileirar_comanda(pedido)
    comanda = (
        ComandaImpressao.objetos.por_unidade(pedido.unidade_id)
        .select_for_update()
        .get(pedido=pedido)
    )
    comanda.revisao += 1
    comanda.reserva = comanda.estacao = comanda.reservada_ate = None
    comanda.enviada_em = comanda.disparada_em = None
    comanda.save()
    EventoPedido.objects.create(
        pedido=pedido,
        tipo="comanda_corrigida",
        de_estado=pedido.estado,
        para_estado=pedido.estado,
        detalhes={"revisao": comanda.revisao},
    )


def _ocupar_estacao(unidade, identificador):
    agora = timezone.now()
    EstacaoImpressao.objetos.por_unidade(unidade).get_or_create(
        unidade=unidade, defaults={"identificador": identificador, "vence_em": agora}
    )
    estacao = (
        EstacaoImpressao.objetos.por_unidade(unidade)
        .select_for_update()
        .get(unidade=unidade)
    )
    if estacao.identificador != identificador and estacao.vence_em > agora:
        raise ImpressaoIndisponivel(
            "Outra estação da cozinha está recebendo as comandas."
        )
    estacao.identificador = identificador
    estacao.vence_em = agora + PRAZO_RESERVA
    estacao.save(update_fields=["identificador", "vence_em", "atualizado_em"])


@transaction.atomic
def reservar_comanda(*, unidade, estacao):
    unidade.refresh_from_db(fields=["impressao_automatica"])
    if not unidade.impressao_automatica:
        return None
    _ocupar_estacao(unidade, estacao)
    agora = timezone.now()
    comanda = (
        ComandaImpressao.objetos.por_unidade(unidade)
        .select_for_update(of=("self",))
        .filter(_comandas_aptas())
        .filter(
            enviada_em__isnull=True,
            pedido__aceito_em__isnull=False,
        )
        .filter(
            Q(reserva__isnull=True) | Q(reservada_ate__lte=agora) | Q(estacao=estacao)
        )
        .order_by("criado_em", "id")
        .first()
    )
    if comanda is None:
        return None
    if (
        comanda.estacao != estacao
        or not comanda.reserva
        or comanda.reservada_ate <= agora
    ):
        comanda.reserva = uuid4()
        comanda.estacao = estacao
    comanda.reservada_ate = agora + PRAZO_RESERVA
    comanda.save(update_fields=["reserva", "estacao", "reservada_ate", "atualizado_em"])
    return comanda, consultar_pedido_historico(
        unidade=unidade, pedido_id=comanda.pedido_id
    )


@transaction.atomic
def autorizar_envio_comanda(*, unidade, comanda_id, estacao, reserva, ator):
    unidade.refresh_from_db(fields=["impressao_automatica"])
    _ocupar_estacao(unidade, estacao)
    pedido_id = (
        ComandaImpressao.objetos.por_unidade(unidade)
        .filter(pk=comanda_id)
        .values_list("pedido_id", flat=True)
        .first()
    )
    if pedido_id is None:
        raise ImpressaoIndisponivel("Comanda não disponível nesta unidade.")
    Pedido.objetos.por_unidade(unidade).select_for_update().get(pk=pedido_id)
    comanda = (
        ComandaImpressao.objetos.por_unidade(unidade)
        .select_for_update(of=("self",))
        .select_related("pedido")
        .filter(_comandas_aptas())
        .filter(
            pk=comanda_id,
            estacao=estacao,
            reserva=reserva,
            reservada_ate__gt=timezone.now(),
            enviada_em__isnull=True,
            pedido__aceito_em__isnull=False,
        )
        .first()
    )
    if not unidade.impressao_automatica or comanda is None:
        raise ImpressaoIndisponivel(
            "Esta comanda já foi solicitada ou a reserva não está mais disponível. "
            "Confira a impressora antes de reimprimir."
        )
    comanda.enviada_em = timezone.now()
    comanda.save(update_fields=["enviada_em", "atualizado_em"])
    EventoPedido.objects.create(
        pedido=comanda.pedido,
        ator=ator,
        tipo="impressao_solicitada",
        de_estado=comanda.pedido.estado,
        para_estado=comanda.pedido.estado,
    )


@transaction.atomic
def registrar_disparo_comanda(*, unidade, comanda_id, estacao, reserva, ator):
    """Libera preparo após a estação disparar print; não confirma saída física."""
    consulta = ComandaImpressao.objetos.por_unidade(unidade)
    pedido_id = (
        consulta.filter(pk=comanda_id).values_list("pedido_id", flat=True).first()
    )
    if pedido_id is None:
        raise ImpressaoIndisponivel("Comanda não disponível nesta unidade.")
    # A ordem das travas acompanha os outros comandos operacionais do pedido.
    pedido = Pedido.objetos.por_unidade(unidade).select_for_update().get(pk=pedido_id)
    comanda = consulta.select_for_update().get(pk=comanda_id)
    if (
        comanda.estacao != estacao
        or comanda.reserva != reserva
        or not comanda.enviada_em
    ):
        raise ImpressaoIndisponivel("O disparo não corresponde à comanda autorizada.")
    if comanda.disparada_em:
        return
    estados = (
        (EstadoPedido.CONFIRMADO,)
        if comanda.revisao == 1
        else (
            EstadoPedido.CONFIRMADO,
            EstadoPedido.EM_PREPARO,
            EstadoPedido.PRONTO,
            EstadoPedido.CANCELADO,
        )
    )
    if pedido.estado not in estados or not pedido.aceito_em:
        raise ImpressaoIndisponivel("O pedido não aguarda esta impressão.")
    comanda.disparada_em = timezone.now()
    comanda.save(update_fields=["disparada_em", "atualizado_em"])
    EventoPedido.objects.create(
        pedido=pedido,
        ator=ator,
        tipo="impressao_disparada",
        de_estado=pedido.estado,
        para_estado=pedido.estado,
    )
    if pedido.estado == EstadoPedido.CONFIRMADO:
        _alterar_estado_e_registrar_evento(
            pedido=pedido,
            para_estado=EstadoPedido.EM_PREPARO,
            ator=None,
            tipo_evento="preparo_iniciado",
        )


@transaction.atomic
def reenviar_comanda(*, unidade, pedido_id, ator):
    """Recuperação deliberada pela gestão após conferir papel e spooler."""
    _validar_permissao_operacional(ator, unidade, PAPEIS_QUE_CANCELAM)
    pedido = (
        Pedido.objetos.por_unidade(unidade)
        .select_for_update()
        .filter(pk=pedido_id)
        .first()
    )
    comanda = (
        ComandaImpressao.objetos.por_unidade(unidade)
        .select_for_update()
        .filter(pedido_id=pedido_id)
        .first()
    )
    unidade.refresh_from_db(fields=["impressao_automatica"])
    if (
        pedido is None
        or pedido.estado
        not in (
            EstadoPedido.CONFIRMADO,
            EstadoPedido.EM_PREPARO,
            EstadoPedido.PRONTO,
            EstadoPedido.CANCELADO,
        )
        or not pedido.aceito_em
        or comanda is None
        or comanda.disparada_em
        or not comanda.enviada_em
        or not unidade.impressao_automatica
    ):
        raise ImpressaoIndisponivel(
            "Este pedido não possui envio interrompido para recuperar."
        )
    if comanda.revisao == 1 and pedido.estado != EstadoPedido.CONFIRMADO:
        raise ImpressaoIndisponivel("Este pedido não aguarda a primeira comanda.")
    if comanda.reservada_ate > timezone.now():
        raise ImpressaoIndisponivel(
            "A estação ainda pode estar imprimindo. Aguarde dois minutos "
            "e confira a Epson antes de reenviar."
        )
    comanda.reserva = None
    comanda.estacao = None
    comanda.reservada_ate = None
    comanda.enviada_em = None
    comanda.save(
        update_fields=[
            "reserva",
            "estacao",
            "reservada_ate",
            "enviada_em",
            "atualizado_em",
        ]
    )
    EventoPedido.objects.create(
        pedido=pedido,
        ator=ator,
        tipo="impressao_reagendada",
        de_estado=pedido.estado,
        para_estado=pedido.estado,
    )
    return pedido
