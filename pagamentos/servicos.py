"""Toda a regra de negócio de pagamento (ADR-004)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from auditoria.servicos import registrar_evento
from contas.models import Usuario
from pedidos.models import EstadoPedido, EventoPedido, Pedido
from pedidos.servicos import (
    ItemPedidoInvalido,
    ItemSolicitado,
    PedidoNaoAguardaPagamento,
    PermissaoOperacionalNegada,
    ValorPagoDivergente,
    cancelar_por_pagamento_expirado,
    criar_pedido,
    validar_disponibilidade_cardapio,
)
from pedidos.servicos import confirmar_pagamento as confirmar_pedido_pago
from unidades.models import Unidade, VinculoUsuarioUnidade
from unidades.servicos import (
    RecursoPublicoNaoEncontrado,
    obter_unidade_publica,
    papeis_estorno_integral_unidade,
)

from .gateway import (
    EstadoCobranca,
    GatewayPixFalso,
    GatewayPixIndisponivel,
    ambiente_pagamento_ativo,
    obter_gateway,
)
from .models import (
    DevolucaoPix,
    EstadoPagamento,
    MetodoPagamento,
    Pagamento,
)
from .pagbank import GatewayPagBank, identificador_pagbank

ESTADOS_VIVOS = frozenset({EstadoPagamento.PENDENTE, EstadoPagamento.APROVADO})


class PedidoNaoAceitaCobranca(ValueError):
    pass


@transaction.atomic
def criar_cobranca_pix(pedido: Pedido) -> Pagamento:
    """Abre uma cobrança Pix para um pedido que ainda espera pagamento."""
    pedido = (
        Pedido.objetos.por_unidade(pedido.unidade_id)
        .select_for_update(of=("self",))
        .select_related("unidade")
        .get(pk=pedido.pk)
    )
    if pedido.estado != EstadoPedido.CRIADO:
        raise PedidoNaoAceitaCobranca(
            "Só um pedido em criado aceita cobrança; este está "
            f"{pedido.get_estado_display().lower()}."
        )
    if settings.GATEWAY_PIX == "pagbank":
        raise PedidoNaoAceitaCobranca("Use o checkout para criar uma cobrança PagBank.")

    vivos = Pagamento.objetos.por_unidade(pedido.unidade).filter(
        pedido=pedido,
        estado__in=ESTADOS_VIVOS,
    )
    if vivos.exists():
        raise PedidoNaoAceitaCobranca(
            "O pedido já tem uma cobrança pendente ou aprovada."
        )

    cobranca = obter_gateway().criar_cobranca(
        valor=pedido.total,
        referencia=pedido.numero,
        expira_em_segundos=settings.PIX_TTL_SEGUNDOS,
    )

    return Pagamento.objetos.por_unidade(pedido.unidade).create(
        unidade=pedido.unidade,
        pedido=pedido,
        estado=EstadoPagamento.PENDENTE,
        metodo=MetodoPagamento.PIX,
        valor=pedido.total,
        identificador_gateway=cobranca.identificador_gateway,
        codigo_copia_e_cola=cobranca.codigo_copia_e_cola,
        expira_em=cobranca.expira_em,
    )


TRANSICOES_PAGAMENTO = frozenset(
    {
        (EstadoPagamento.PENDENTE, EstadoPagamento.APROVADO),
        (EstadoPagamento.PENDENTE, EstadoPagamento.EXPIRADO),
        (EstadoPagamento.PENDENTE, EstadoPagamento.RECUSADO),
        (EstadoPagamento.APROVADO, EstadoPagamento.ESTORNADO),
    }
)


class PagamentoNaoEncontrado(LookupError):
    pass


class TransicaoPagamentoInvalida(ValueError):
    pass


def _bloquear_pagamento(pagamento_id: int) -> Pagamento:
    try:
        # O worker recebe apenas o id. Resolve a unidade explicitamente e mantém
        # a ordem pedido -> pagamento, a mesma da criação e do cancelamento.
        referencia = (
            Pagamento.objetos.sem_escopo()
            .only("pedido_id", "unidade_id")
            .get(pk=pagamento_id)
        )
        pedido = (
            Pedido.objetos.por_unidade(referencia.unidade_id)
            .select_for_update(of=("self",))
            .get(pk=referencia.pedido_id)
        )
        pagamento = (
            Pagamento.objetos.por_unidade(referencia.unidade_id)
            .select_for_update(of=("self",))
            .select_related("unidade")
            .get(id=pagamento_id)
        )
        pagamento.pedido = pedido
        return pagamento
    except Pagamento.DoesNotExist as erro:
        raise PagamentoNaoEncontrado(str(pagamento_id)) from erro


def _garantir_transicao(de_estado: str, para_estado: str) -> None:
    if (de_estado, para_estado) not in TRANSICOES_PAGAMENTO:
        raise TransicaoPagamentoInvalida(
            f"A transição de {de_estado} para {para_estado} não é permitida."
        )


@transaction.atomic
def aprovar_pagamento(pagamento_id: int) -> Pagamento:
    """Aprova um pagamento pendente e confirma o pedido.

    Idempotente: o pagamento é carregado com `select_for_update` e um segundo
    chamado encontra o estado já mudado e não faz nada.
    """
    pagamento = _bloquear_pagamento(pagamento_id)
    if pagamento.estado == EstadoPagamento.APROVADO:
        return pagamento

    _garantir_transicao(pagamento.estado, EstadoPagamento.APROVADO)

    pagamento.estado = EstadoPagamento.APROVADO
    pagamento.aprovado_em = timezone.now()
    pagamento.save(update_fields=["estado", "aprovado_em", "atualizado_em"])

    confirmar_pedido_pago(
        pedido_id=pagamento.pedido_id,
        unidade=pagamento.unidade,
        valor_pago=pagamento.valor,
        referencia_pagamento=pagamento.identificador_gateway,
    )
    return pagamento


def _transicionar_simples(pagamento_id: int, para_estado: str) -> Pagamento:
    pagamento = _bloquear_pagamento(pagamento_id)
    if pagamento.estado == para_estado:
        return pagamento

    _garantir_transicao(pagamento.estado, para_estado)
    pagamento.estado = para_estado
    pagamento.save(update_fields=["estado", "atualizado_em"])
    return pagamento


@transaction.atomic
def expirar_pagamento(pagamento_id: int) -> Pagamento:
    return _transicionar_simples(pagamento_id, EstadoPagamento.EXPIRADO)


@transaction.atomic
def recusar_pagamento(pagamento_id: int) -> Pagamento:
    return _transicionar_simples(pagamento_id, EstadoPagamento.RECUSADO)


@transaction.atomic
def solicitar_estorno(pagamento_id: int, *, ator) -> Pagamento:
    """Executa no worker o estorno integral autorizado por um gestor da unidade.

    Só persiste sucesso depois da resposta do adaptador. O mesmo identificador
    deve tornar a repetição idempotente também no futuro provedor real.
    """
    pagamento = _bloquear_pagamento(pagamento_id)
    autorizado = (
        ator is not None
        and VinculoUsuarioUnidade.objects.filter(
            usuario_id=ator.pk,
            usuario__is_active=True,
            unidade_id=pagamento.unidade_id,
            ativo=True,
            papel__in=papeis_estorno_integral_unidade(pagamento.unidade.slug),
        ).exists()
    )
    if not autorizado:
        raise PermissaoOperacionalNegada(
            "O estorno exige um gestor ativo da unidade do pagamento."
        )
    if pagamento.estado == EstadoPagamento.ESTORNADO:
        return pagamento
    _garantir_transicao(pagamento.estado, EstadoPagamento.ESTORNADO)
    if (
        DevolucaoPix.objetos.por_unidade(pagamento.unidade_id)
        .filter(pagamento=pagamento, estado="pendente")
        .exists()
    ):
        raise TransicaoPagamentoInvalida(
            "Aguarde a confirmação das devoluções Pix pendentes "
            "antes do estorno integral."
        )
    antes = {
        "estado": pagamento.estado,
        "valor": str(pagamento.valor),
        "pedido_id": pagamento.pedido_id,
    }
    saldo = pagamento.valor - pagamento.valor_devolvido
    identificador = pagamento.identificador_gateway
    if identificador_pagbank(identificador):
        GatewayPagBank().devolver(
            pagamento,
            saldo,
            chave_idempotencia=f"integral:{identificador}",
        )
    else:
        _obter_gateway_legado(identificador).solicitar_estorno(identificador, saldo)
    pagamento.valor_devolvido = pagamento.valor
    pagamento.estado = EstadoPagamento.ESTORNADO
    pagamento.estornado_em = timezone.now()
    pagamento.save(
        update_fields=["estado", "estornado_em", "valor_devolvido", "atualizado_em"]
    )
    if pagamento.unidade.slug == "bh":
        registrar_evento(
            unidade=pagamento.unidade,
            usuario=ator,
            acao="estorno",
            recurso="pagamentos",
            recurso_id=pagamento.id,
            caminho="servico:solicitar_estorno",
            antes=antes,
            depois={
                **antes,
                "estado": pagamento.estado,
                "estornado_em": pagamento.estornado_em,
            },
        )
    EventoPedido.objects.create(
        pedido=pagamento.pedido,
        tipo=(
            "estorno_pos_conclusao"
            if pagamento.pedido.estado == EstadoPedido.CONCLUIDO
            else "estorno_realizado"
        ),
        de_estado=pagamento.pedido.estado,
        para_estado=pagamento.pedido.estado,
        ator=ator,
        detalhes={
            "referencia_pagamento": pagamento.identificador_gateway,
            "valor": str(saldo),
        },
    )
    return pagamento


def estornar_com_ator(pagamento_id: int, ator_id: int) -> None:
    """Resolve o ator persistido para a execução assíncrona do contrato de estorno."""
    ator = Usuario.objects.get(pk=ator_id)
    solicitar_estorno(pagamento_id, ator=ator)


def consultar_cobrancas_para_expiracao() -> list[str]:
    """Varredura global explícita; cada cobrança será conciliada na própria unidade."""
    agora = timezone.now()
    return list(
        Pagamento.objetos.sem_escopo()
        .filter(ambiente_pagbank=ambiente_pagamento_ativo())
        .filter(
            Q(
                estado=EstadoPagamento.PENDENTE,
                expira_em__lte=agora,
                cobranca_cartao_iniciada=False,
            )
            | Q(
                estado__in=(EstadoPagamento.EXPIRADO, EstadoPagamento.RECUSADO),
                pedido__estado=EstadoPedido.CRIADO,
            )
        )
        .values_list("identificador_gateway", flat=True)
    )


def consultar_cobrancas_para_verificacao(metodo: str | None = None) -> list[str]:
    """Seleciona cobranças pendentes para a consulta de reserva."""
    agora = timezone.now()
    pendentes = Pagamento.objetos.sem_escopo().filter(
        ambiente_pagbank=ambiente_pagamento_ativo(),
        estado=EstadoPagamento.PENDENTE,
    )
    if metodo is not None:
        pendentes = pendentes.filter(metodo=metodo)
    if metodo == MetodoPagamento.PIX:
        pendentes = pendentes.filter(
            criado_em__lte=agora - timedelta(seconds=5),
            expira_em__gt=agora,
        ).exclude(identificador_gateway__startswith="pagbank-pendente-")
    else:
        pendentes = pendentes.filter(criado_em__lt=agora - timedelta(minutes=2))
    return list(pendentes.values_list("identificador_gateway", flat=True))


@transaction.atomic
def conciliar_evento_pagamento(
    identificador_gateway: str, *, expirar_vencido: bool = False
) -> None:
    # A notificação validada e a consulta de reserva usam o mesmo fluxo.
    # Só a consulta ao gateway determina a transição do pagamento.
    referencia = (
        Pagamento.objetos.sem_escopo()
        .filter(identificador_gateway=identificador_gateway)
        .values_list("id", flat=True)
        .first()
    )
    if referencia is None:
        return
    pagamento = _bloquear_pagamento(referencia)
    if pagamento.ambiente_pagbank != ambiente_pagamento_ativo():
        return
    if pagamento.estado == EstadoPagamento.PENDENTE:
        pagamento = _conciliar_pendente(pagamento, expirar_vencido)
    if expirar_vencido:
        _cancelar_se_nao_ha_cobranca_viva(pagamento)


def _conciliar_pendente(pagamento: Pagamento, expirar_vencido: bool) -> Pagamento:
    identificador = pagamento.identificador_gateway
    if identificador.startswith("pagbank-pendente-"):
        if expirar_vencido and pagamento.expira_em <= timezone.now():
            return expirar_pagamento(pagamento.id)
        return pagamento
    if identificador_pagbank(identificador):
        cobranca = GatewayPagBank().consultar(identificador)
        return _conciliar_pagbank(pagamento, cobranca, expirar_vencido)
    return _conciliar_falso(pagamento, expirar_vencido)


def _conciliar_falso(pagamento: Pagamento, expirar_vencido: bool) -> Pagamento:
    identificador = pagamento.identificador_gateway
    estado_gateway = _obter_gateway_legado(identificador).consultar(identificador)
    if estado_gateway == EstadoCobranca.APROVADA:
        try:
            return aprovar_pagamento(pagamento.id)
        except (ValorPagoDivergente, PedidoNaoAguardaPagamento) as erro:
            # A falha permanente preserva o dinheiro pendente para investigação.
            # O savepoint da aprovação desfez a transição, mas a auditoria fica.
            _registrar_divergencia(pagamento, erro)
    elif estado_gateway == EstadoCobranca.RECUSADA:
        return recusar_pagamento(pagamento.id)
    elif estado_gateway == EstadoCobranca.EXPIRADA or (
        expirar_vencido and pagamento.expira_em <= timezone.now()
    ):
        return expirar_pagamento(pagamento.id)
    return pagamento


def _obter_gateway_legado(identificador):
    if settings.GATEWAY_PIX == "pagbank":
        return obter_gateway(identificador)
    return obter_gateway()


def _conciliar_pagbank(pagamento, cobranca, expirar_vencido=False):
    vencido = expirar_vencido and pagamento.expira_em <= timezone.now()
    if cobranca is None:
        if vencido and not pagamento.cobranca_cartao_iniciada:
            return expirar_pagamento(pagamento.id)
        return pagamento
    if not cobranca.corresponde(pagamento):
        _registrar_divergencia(pagamento, ValueError("Cobrança PagBank divergente."))
        return pagamento
    if cobranca.estado == EstadoCobranca.APROVADA:
        if cobranca.pagamento_integral():
            return _aprovar_pagbank(pagamento)
        _registrar_divergencia(
            pagamento, ValueError("Valor pago no PagBank divergente.")
        )
        return pagamento
    if cobranca.estado == EstadoCobranca.RECUSADA:
        return recusar_pagamento(pagamento.id)
    if pagamento.metodo == MetodoPagamento.PIX:
        return _atualizar_pix_pagbank(pagamento, cobranca, expirar_vencido)
    # Um cartão em análise pode ser aprovado após a validade original do checkout.
    return pagamento


def _aprovar_pagbank(pagamento):
    try:
        return aprovar_pagamento(pagamento.id)
    except (ValorPagoDivergente, PedidoNaoAguardaPagamento) as erro:
        _registrar_divergencia(pagamento, erro)
        return pagamento


def _atualizar_pix_pagbank(pagamento, cobranca, expirar_vencido):
    if cobranca.expira_em is None or not cobranca.pix:
        raise GatewayPixIndisponivel("O PagBank não informou os dados do Pix.")
    if expirar_vencido and cobranca.expira_em <= timezone.now():
        return expirar_pagamento(pagamento.id)
    if (pagamento.codigo_copia_e_cola, pagamento.expira_em) != (
        cobranca.pix,
        cobranca.expira_em,
    ):
        pagamento.codigo_copia_e_cola = cobranca.pix
        pagamento.expira_em = cobranca.expira_em
        pagamento.save(
            update_fields=["codigo_copia_e_cola", "expira_em", "atualizado_em"]
        )
    return pagamento


def _registrar_divergencia(pagamento: Pagamento, erro: Exception) -> None:
    EventoPedido.objects.get_or_create(
        pedido=pagamento.pedido,
        tipo="pagamento_divergente",
        detalhes__referencia_pagamento=pagamento.identificador_gateway,
        defaults={
            "detalhes": {
                "referencia_pagamento": pagamento.identificador_gateway,
                "erro": str(erro),
            }
        },
    )


def _cancelar_se_nao_ha_cobranca_viva(pagamento: Pagamento) -> None:
    if pagamento.pedido.estado != EstadoPedido.CRIADO:
        return
    vivos = Pagamento.objetos.por_unidade(pagamento.unidade_id).filter(
        pedido_id=pagamento.pedido_id, estado__in=ESTADOS_VIVOS
    )
    if not vivos.exists():
        cancelar_por_pagamento_expirado(
            pedido_id=pagamento.pedido_id, unidade=pagamento.unidade
        )


@transaction.atomic
def realizar_checkout(
    *,
    slug_unidade: str,
    itens: list[ItemSolicitado],
    chave_checkout=None,
    total_conferido=None,
    dados_pagamento=None,
    lembrar_cliente=None,
    **dados_pedido,
) -> Pedido:
    """Cria snapshots e cobrança juntos; indisponibilidade desfaz o checkout."""
    unidade = obter_unidade_publica(slug_unidade)
    # Serializa a criação por unidade, inclusive requisições com a mesma chave.
    unidade = Unidade.objects.select_for_update().get(pk=unidade.pk)
    entrada = {
        "itens": [asdict(item) for item in itens],
        "dados": dados_pedido,
        "total_conferido": total_conferido,
    }
    if dados_pagamento is not None:
        entrada["dados_pagamento"] = dados_pagamento
    assinatura = hashlib.sha256(
        json.dumps(entrada, sort_keys=True, default=str).encode()
    ).hexdigest()
    if chave_checkout:
        anterior = (
            Pedido.objetos.por_unidade(unidade)
            .filter(chave_checkout=chave_checkout)
            .first()
        )
        if anterior:
            if anterior.assinatura_checkout != assinatura:
                raise PedidoNaoAceitaCobranca(
                    "Esta tentativa já criou outro pedido. "
                    "Confira antes de tentar novamente."
                )
            return consultar_acompanhamento(
                anterior.codigo_publico, slug_unidade=slug_unidade
            )
    validar_disponibilidade_cardapio(unidade)
    pedido = criar_pedido(
        unidade=unidade, itens=itens, lembrar_cliente=lembrar_cliente, **dados_pedido
    )
    if total_conferido is not None and pedido.total != total_conferido:
        raise ItemPedidoInvalido(
            "O preço ou o frete mudou. Volte ao carrinho e confira o total atualizado."
        )
    if chave_checkout:
        pedido.chave_checkout = chave_checkout
        pedido.assinatura_checkout = assinatura
        pedido.save(update_fields=["chave_checkout", "assinatura_checkout"])
    if dados_pagamento is None:
        pedido.pagamento_atual = criar_cobranca_pix(pedido)
    else:
        pedido.pagamento_atual = Pagamento.objetos.por_unidade(unidade).create(
            unidade=unidade,
            pedido=pedido,
            metodo=dados_pagamento["metodo"],
            ambiente_pagbank=ambiente_pagamento_ativo(),
            valor=pedido.total,
            identificador_gateway=f"pagbank-pendente-{pedido.codigo_publico}",
            expira_em=timezone.now() + timedelta(seconds=settings.PIX_TTL_SEGUNDOS),
        )
    return pedido


@transaction.atomic
def _registrar_pedido_pagbank(pagamento_id, dados, gateway):
    pagamento = _bloquear_pagamento(pagamento_id)
    if pagamento.ambiente_pagbank != gateway.ambiente:
        raise PedidoNaoAceitaCobranca("O ambiente de pagamento mudou. Refaça o pedido.")
    if (
        pagamento.identificador_gateway.startswith("pagbank-pendente-")
        and pagamento.estado == EstadoPagamento.PENDENTE
        and pagamento.expira_em > timezone.now()
    ):
        # O pedido remoto nasce sem débito. No Pix, o código só é exibido após
        # a persistência. No cartão, a captura ocorre em outra transação.
        identificador, cobranca = gateway.criar_pedido(pagamento, dados)
        pagamento.identificador_gateway = identificador
        pagamento.save(update_fields=["identificador_gateway", "atualizado_em"])
        if cobranca is not None:
            _conciliar_pagbank(pagamento, cobranca)
    if (
        pagamento.metodo == MetodoPagamento.CARTAO_CREDITO
        and identificador_pagbank(pagamento.identificador_gateway)
        and pagamento.estado == EstadoPagamento.PENDENTE
        and pagamento.expira_em > timezone.now()
        and not pagamento.cobranca_cartao_iniciada
    ):
        pagamento.cobranca_cartao_iniciada = True
        pagamento.save(update_fields=["cobranca_cartao_iniciada", "atualizado_em"])


def pagar_checkout_pagbank(pedido, dados, cartao_criptografado, gateway):
    pagamento_id = pedido.pagamento_atual.id
    _registrar_pedido_pagbank(pagamento_id, dados, gateway)
    # O identificador remoto já está persistido antes da primeira cobrança. Se
    # a resposta se perder, a consulta ou o webhook recupera a mesma cobrança.
    if dados["metodo"] == MetodoPagamento.CARTAO_CREDITO:
        with transaction.atomic():
            pagamento = _bloquear_pagamento(pagamento_id)
            if pagamento.estado == EstadoPagamento.PENDENTE:
                _pagar_cartao_pendente(pagamento, cartao_criptografado, gateway)
    return consultar_acompanhamento(pedido.codigo_publico)


def _pagar_cartao_pendente(pagamento, cartao_criptografado, gateway):
    identificador = pagamento.identificador_gateway
    cobranca = (
        gateway.consultar(identificador)
        if identificador_pagbank(identificador)
        else None
    )
    if cobranca is None and pagamento.expira_em > timezone.now():
        cobranca = gateway.pagar_com_cartao(pagamento, cartao_criptografado)
    _conciliar_pagbank(pagamento, cobranca, expirar_vencido=True)


@transaction.atomic
def simular_pagamento(*, slug_unidade: str, codigo_publico: str) -> Pedido:
    if (
        not settings.AMBIENTE_HOMOLOGACAO
        or slug_unidade != "bh"
        or settings.GATEWAY_PIX != "falso"
    ):
        raise RecursoPublicoNaoEncontrado("Recurso não encontrado.")
    gateway = obter_gateway()
    if not isinstance(gateway, GatewayPixFalso):
        raise RecursoPublicoNaoEncontrado("Recurso não encontrado.")
    pedido = consultar_acompanhamento(codigo_publico, slug_unidade=slug_unidade)
    if pedido.pagamento_atual is None:
        raise PedidoNaoAceitaCobranca("O pedido não possui cobrança pendente.")
    pagamento = _bloquear_pagamento(pedido.pagamento_atual.id)
    if pagamento.estado == EstadoPagamento.APROVADO:
        return consultar_acompanhamento(codigo_publico, slug_unidade=slug_unidade)
    if (
        pagamento.estado != EstadoPagamento.PENDENTE
        or pagamento.expira_em <= timezone.now()
        or pagamento.pedido.estado != EstadoPedido.CRIADO
    ):
        raise PedidoNaoAceitaCobranca("Esta cobrança não pode mais ser aprovada.")
    gateway.aprovar(pagamento.identificador_gateway)
    conciliar_evento_pagamento(pagamento.identificador_gateway)
    return consultar_acompanhamento(codigo_publico, slug_unidade=slug_unidade)


def consultar_acompanhamento(
    codigo_publico: str, *, slug_unidade: str | None = None
) -> Pedido:
    # Exceção explícita ao escopo: o token opaco resolve a unidade no servidor.
    try:
        consulta = Pedido.objetos.sem_escopo().select_related(
            "unidade", "entrega_ifood"
        )
        if slug_unidade is not None:
            consulta = consulta.filter(unidade__slug=slug_unidade)
        pedido = consulta.get(codigo_publico=codigo_publico)
    except Pedido.DoesNotExist as erro:
        raise RecursoPublicoNaoEncontrado("Pedido não encontrado.") from erro
    pedido.pagamento_atual = (
        Pagamento.objetos.por_unidade(pedido.unidade_id)
        .filter(pedido=pedido)
        .order_by("-criado_em", "-id")
        .first()
    )
    return pedido


@transaction.atomic
def regenerar_pix(codigo_publico: str) -> Pedido:
    pedido = consultar_acompanhamento(codigo_publico)
    if settings.GATEWAY_PIX == "pagbank":
        raise PedidoNaoAceitaCobranca(
            "Para gerar uma nova cobrança, volte ao cardápio e refaça o pedido."
        )
    pedido.pagamento_atual = criar_cobranca_pix(pedido)
    return pedido
