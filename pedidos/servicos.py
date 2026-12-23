import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import partial
from zoneinfo import ZoneInfo

from django.core.paginator import EmptyPage, Page, Paginator
from django.db import transaction
from django.db.models import Prefetch, Q, QuerySet
from django.utils import timezone

from cardapio.models import Adicional, Produto
from cardapio.servicos import obter_produto_publico, preco_base_combo_percentual
from contas.models import Usuario
from mensagens.agendamento import (
    agendar_aviso_estado,
    agendar_mensagens_pagamento,
)
from pagamentos.models import DevolucaoPix, EstadoPagamento
from unidades.models import (
    PERCENTUAL_CUPOM_PRIMEIRA_COMPRA,
    CupomPromocional,
    ModoFrete,
    PapelUsuarioUnidade,
    Unidade,
    VinculoUsuarioUnidade,
)
from unidades.servicos import (
    PAPEIS_OPERACIONAIS_UNIDADE,
    EstadoCardapio,
    RecursoPublicoNaoEncontrado,
    calcular_estado_cardapio,
    obter_unidade_publica,
)

from .models import (
    AdicionalItemPedido,
    AjusteItemPedido,
    EstadoPedido,
    EventoPedido,
    ItemPedido,
    Pedido,
    SequenciaPedido,
    TipoEntrega,
)
from .rotas_entrega import TrajetoNaoEncontrado, distancia_por_trajeto

ZERO = Decimal("0.00")
LIMITES_ENDERECO = {
    "cep": 9,
    "logradouro": 200,
    "numero": 30,
    "bairro": 100,
    "cidade": 100,
    "complemento": 200,
}
CAMPOS_OBRIGATORIOS_ENDERECO = LIMITES_ENDERECO.keys() - {"complemento"}
TRANSICOES_OPERACIONAIS = frozenset(
    {
        (EstadoPedido.CONFIRMADO, EstadoPedido.EM_PREPARO),
        (EstadoPedido.EM_PREPARO, EstadoPedido.PRONTO),
        (EstadoPedido.PRONTO, EstadoPedido.CONCLUIDO),
        (EstadoPedido.PRONTO, EstadoPedido.SAIU_PARA_ENTREGA),
        (EstadoPedido.SAIU_PARA_ENTREGA, EstadoPedido.CONCLUIDO),
    }
)
PAPEIS_QUE_CANCELAM = frozenset(
    {
        PapelUsuarioUnidade.ADMIN_GERAL,
        PapelUsuarioUnidade.GERENTE_UNIDADE,
    }
)
ESTADOS_DEPENDENTES_DE_ESTORNO = frozenset(
    {
        EstadoPedido.CONFIRMADO,
        EstadoPedido.EM_PREPARO,
        EstadoPedido.PRONTO,
        EstadoPedido.SAIU_PARA_ENTREGA,
        EstadoPedido.CONCLUIDO,
    }
)
# Pronto (retirada) e saída avisam o cliente; o aviso espera este prazo para que um
# toque errado possa ser desfeito antes de chegar ao WhatsApp.
JANELA_DESFAZER = timedelta(seconds=10)
ESTADOS_FILA_OPERACIONAL = frozenset(
    {
        EstadoPedido.CONFIRMADO,
        EstadoPedido.EM_PREPARO,
        EstadoPedido.PRONTO,
        EstadoPedido.SAIU_PARA_ENTREGA,
    }
)


class ItemPedidoInvalido(ValueError):
    pass


class SelecaoAdicionaisInvalida(ValueError):
    pass


class TipoAtendimentoIndisponivel(ValueError):
    pass


class EnderecoEntregaInvalido(ValueError):
    pass


class DadosClienteInvalidos(ValueError):
    pass


class ConfiguracaoFreteInvalida(ValueError):
    pass


class CupomInvalido(ValueError):
    pass


class PedidoOperacionalNaoEncontrado(LookupError):
    pass


class PeriodoHistoricoInvalido(ValueError):
    pass


class PaginaHistoricoInvalida(ValueError):
    pass


class PermissaoOperacionalNegada(PermissionError):
    pass


class TransicaoPedidoInvalida(ValueError):
    pass


class MotivoCancelamentoObrigatorio(ValueError):
    pass


class CancelamentoAguardaPagamento(ValueError):
    pass


class PedidoNaoAguardaPagamento(ValueError):
    pass


class ValorPagoDivergente(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ItemSolicitado:
    produto_id: int
    quantidade: int = 1
    adicionais_ids: tuple[int, ...] = ()
    observacao: str = ""


@dataclass(frozen=True, slots=True)
class AdicionalCalculado:
    adicional: Adicional


@dataclass(frozen=True, slots=True)
class ItemCalculado:
    produto: Produto
    preco_base: Decimal
    quantidade: int
    adicionais: tuple[AdicionalCalculado, ...]
    observacao: str
    total: Decimal


@dataclass(frozen=True)
class ResumoCheckout:
    itens: tuple[ItemCalculado, ...]
    subtotal: Decimal
    desconto: Decimal
    taxa_entrega: Decimal
    tempo_estimado_min: int
    cupom_codigo: str
    desconto_primeira_compra: bool
    cupom_frete_gratis: bool

    @property
    def total(self) -> Decimal:
        return self.subtotal - self.desconto + self.taxa_entrega


def consultar_fila_pedidos(
    *,
    unidade: Unidade,
    estado: str | None = None,
) -> QuerySet[Pedido]:
    """Consulta a fila FIFO da unidade usando apenas os snapshots do pedido."""
    estados = (estado,) if estado else ESTADOS_FILA_OPERACIONAL
    itens = ItemPedido.objects.order_by("id").prefetch_related(
        Prefetch(
            "adicionais",
            queryset=AdicionalItemPedido.objects.order_by("id"),
        ),
        Prefetch(
            "ajustes",
            queryset=AjusteItemPedido.objetos.por_unidade(unidade).order_by("-id")[:1],
            to_attr="ajustes_da_unidade",
        ),
    )
    return (
        Pedido.objetos.por_unidade(unidade)
        .select_related("entrega_ifood", "comanda_automatica", "contato_whatsapp")
        .filter(estado__in=estados)
        .prefetch_related(
            Prefetch("itens", queryset=itens),
            Prefetch(
                "devolucoes_pix",
                queryset=DevolucaoPix.objetos.por_unidade(unidade)
                .select_related("pagamento")
                .order_by("id"),
                to_attr="devolucoes_da_fila",
            ),
            Prefetch(
                "eventos",
                queryset=EventoPedido.objects.filter(tipo="estado_alterado").order_by(
                    "-id"
                )[:1],
                to_attr="mudancas_da_fila",
            ),
        )
        .order_by("criado_em", "id")
    )


def consultar_historico_pedidos(
    *,
    unidade: Unidade,
    inicio: date,
    fim: date,
    estado: str | None = None,
    numero: str = "",
    pagina: int = 1,
) -> Page:
    """Consulta paginada por criação, independente do polling da fila."""
    if not 0 <= (fim - inicio).days <= 365:
        raise PeriodoHistoricoInvalido("Escolha um período de 1 a 366 dias.")
    fuso = ZoneInfo(unidade.fuso_horario)
    pedidos = Pedido.objetos.por_unidade(unidade).filter(
        criado_em__gte=datetime.combine(inicio, time.min, tzinfo=fuso),
        criado_em__lte=datetime.combine(fim, time.max, tzinfo=fuso),
    )
    if estado:
        pedidos = pedidos.filter(estado=estado)
    if numero.strip():
        pedidos = pedidos.filter(numero__icontains=numero.strip())
    pedidos = pedidos.only(
        "id", "numero", "estado", "tipo_entrega", "cliente_nome", "total", "criado_em"
    ).order_by("-criado_em", "-id")
    try:
        return Paginator(pedidos, 20).page(pagina)
    except EmptyPage as erro:
        raise PaginaHistoricoInvalida(
            "Esta página não existe. Volte à primeira página."
        ) from erro


def consultar_pedido_historico(*, unidade: Unidade, pedido_id: int) -> Pedido:
    """Lê snapshots e eventos apenas após delimitar a unidade autorizada."""
    itens = ItemPedido.objects.order_by("id").prefetch_related(
        Prefetch("adicionais", queryset=AdicionalItemPedido.objects.order_by("id"))
    )
    try:
        return (
            Pedido.objetos.por_unidade(unidade)
            .prefetch_related(Prefetch("itens", queryset=itens), "eventos")
            .get(pk=pedido_id)
        )
    except Pedido.DoesNotExist as erro:
        raise PedidoOperacionalNaoEncontrado("Pedido não encontrado.") from erro


def alterar_estado_pedido(
    *,
    pedido_id: int,
    unidade: Unidade,
    para_estado: str,
    ator: Usuario,
    motivo: str = "",
) -> Pedido:
    """Encaminha uma mudança para a regra de transição ou cancelamento."""
    if para_estado == EstadoPedido.CANCELADO:
        return cancelar_pedido(
            pedido_id=pedido_id,
            unidade=unidade,
            ator=ator,
            motivo=motivo,
        )
    return transicionar_pedido(
        pedido_id=pedido_id,
        unidade=unidade,
        para_estado=para_estado,
        ator=ator,
    )


@transaction.atomic
def transicionar_pedido(
    *,
    pedido_id: int,
    unidade: Unidade,
    para_estado: str,
    ator: Usuario,
) -> Pedido:
    pedido = _bloquear_pedido(pedido_id, unidade)
    _validar_permissao_operacional(ator, unidade, PAPEIS_OPERACIONAIS_UNIDADE)
    de_estado = pedido.estado

    if (de_estado, para_estado) == (EstadoPedido.CRIADO, EstadoPedido.CONFIRMADO):
        raise TransicaoPedidoInvalida(
            "A confirmação depende do futuro pagamento online e não pode ser manual."
        )
    if (de_estado, para_estado) not in TRANSICOES_OPERACIONAIS:
        raise TransicaoPedidoInvalida(
            f"A transição de {de_estado} para {para_estado} não é permitida."
        )
    _validar_rota_de_entrega(pedido, para_estado)
    if para_estado in (EstadoPedido.SAIU_PARA_ENTREGA, EstadoPedido.CONCLUIDO):
        from .models import EstadoEntregaIfood

        entrega = getattr(pedido, "entrega_ifood", None)
        if entrega and entrega.estado not in {
            EstadoEntregaIfood.CANCELADA,
            EstadoEntregaIfood.FALHOU,
        }:
            raise TransicaoPedidoInvalida(
                "Aguarde a confirmação da entrega pelo iFood."
            )

    unidade.refresh_from_db(fields=["impressao_automatica"])
    if unidade.impressao_automatica and para_estado == EstadoPedido.EM_PREPARO:
        raise TransicaoPedidoInvalida(
            "O preparo aguarda o disparo da impressão da comanda."
        )

    if unidade.impressao_automatica and para_estado in (
        EstadoPedido.PRONTO,
        EstadoPedido.SAIU_PARA_ENTREGA,
        EstadoPedido.CONCLUIDO,
    ):
        from .models import ComandaImpressao

        if (
            ComandaImpressao.objetos.por_unidade(unidade)
            .filter(
                pedido=pedido,
                revisao__gt=1,
                disparada_em__isnull=True,
            )
            .exists()
        ):
            raise TransicaoPedidoInvalida(
                "Aguarde o disparo da comanda corrigida antes de "
                "finalizar o preparo ou entregar."
            )

    evento = _alterar_estado_e_registrar_evento(
        pedido=pedido,
        para_estado=para_estado,
        ator=ator,
        tipo_evento="estado_alterado",
    )
    concluido = para_estado == EstadoPedido.CONCLUIDO
    if pedido.contato_whatsapp_id and (
        concluido or obter_transicao_desfazivel(pedido) is not None
    ):
        transaction.on_commit(
            partial(
                agendar_aviso_estado,
                pedido.id,
                evento.id,
                aguardar_desfazer=not concluido,
            ),
            robust=True,
        )
    return pedido


def obter_transicao_desfazivel(
    pedido: Pedido, momento: datetime | None = None
) -> EventoPedido | None:
    if hasattr(pedido, "mudancas_da_fila"):
        evento = next(iter(pedido.mudancas_da_fila), None)
    else:
        evento = pedido.eventos.filter(tipo="estado_alterado").order_by("-id").first()
    if evento is None or pedido.estado != evento.para_estado:
        return None
    avisa_cliente = evento.para_estado == EstadoPedido.SAIU_PARA_ENTREGA or (
        evento.para_estado == EstadoPedido.PRONTO
        and pedido.tipo_entrega == TipoEntrega.RETIRADA
    )
    if not avisa_cliente:
        return None
    if (momento or timezone.now()) - evento.criado_em >= JANELA_DESFAZER:
        return None
    return evento


@transaction.atomic
def desfazer_transicao(
    *,
    pedido_id: int,
    unidade: Unidade,
    evento_id: int,
    ator: Usuario,
) -> Pedido:
    pedido = _bloquear_pedido(pedido_id, unidade)
    _validar_permissao_operacional(ator, unidade, PAPEIS_OPERACIONAIS_UNIDADE)
    evento = obter_transicao_desfazivel(pedido)
    if evento is None or evento.id != evento_id:
        raise TransicaoPedidoInvalida(
            "O prazo para desfazer terminou ou o pedido já mudou."
        )
    _alterar_estado_e_registrar_evento(
        pedido=pedido,
        para_estado=evento.de_estado,
        ator=ator,
        tipo_evento="transicao_desfeita",
        detalhes={"evento_desfeito": evento.id},
    )
    return pedido


@transaction.atomic
def aceitar_pedido(*, pedido_id: int, unidade: Unidade, ator: Usuario) -> Pedido:
    pedido = _bloquear_pedido(pedido_id, unidade)
    _validar_permissao_operacional(ator, unidade, PAPEIS_OPERACIONAIS_UNIDADE)
    if pedido.estado != EstadoPedido.CONFIRMADO:
        raise TransicaoPedidoInvalida(
            "Somente um pedido pago e confirmado pode ser aceito."
        )
    if pedido.aceito_em is None:
        unidade.refresh_from_db(fields=["impressao_automatica"])
        _registrar_aceite(pedido, unidade, ator, "aceite_manual")
    return pedido


def _registrar_aceite(pedido, unidade, ator, tipo_evento):
    from django.utils import timezone

    pedido.aceito_em = timezone.now()
    pedido.save(update_fields=["aceito_em", "atualizado_em"])
    EventoPedido.objects.create(
        pedido=pedido,
        ator=ator,
        tipo=tipo_evento,
        de_estado=pedido.estado,
        para_estado=pedido.estado,
    )
    if unidade.impressao_automatica:
        from .servicos_impressao import enfileirar_comanda

        enfileirar_comanda(pedido)
    else:
        _alterar_estado_e_registrar_evento(
            pedido=pedido,
            para_estado=EstadoPedido.EM_PREPARO,
            ator=ator,
            tipo_evento="preparo_iniciado",
        )


@transaction.atomic
def cancelar_pedido(
    *,
    pedido_id: int,
    unidade: Unidade,
    ator: Usuario,
    motivo: str,
) -> Pedido:
    pedido = _bloquear_pedido(pedido_id, unidade)
    _validar_permissao_operacional(ator, unidade, PAPEIS_QUE_CANCELAM)
    motivo_normalizado = motivo.strip()
    if not motivo_normalizado:
        raise MotivoCancelamentoObrigatorio("O motivo do cancelamento é obrigatório.")
    if pedido.estado in ESTADOS_DEPENDENTES_DE_ESTORNO:
        raise CancelamentoAguardaPagamento(
            "O cancelamento deste estado depende do futuro estorno online."
        )
    if pedido.estado != EstadoPedido.CRIADO:
        raise TransicaoPedidoInvalida(
            f"A transição de {pedido.estado} para cancelado não é permitida."
        )

    _alterar_estado_e_registrar_evento(
        pedido=pedido,
        para_estado=EstadoPedido.CANCELADO,
        ator=ator,
        tipo_evento="pedido_cancelado",
        detalhes={"motivo": motivo_normalizado},
    )
    return pedido


@transaction.atomic
def criar_pedido(
    *,
    unidade: Unidade,
    tipo_entrega: str,
    cliente_nome: str,
    cliente_telefone: str,
    itens: list[ItemSolicitado],
    endereco: dict | None = None,
    observacoes: str = "",
    data_referencia: date | None = None,
    lembrar_cliente: bool | None = None,
    cupom_codigo: str = "",
) -> Pedido:
    unidade_publica = _validar_unidade(unidade)
    _validar_tipo_atendimento(unidade_publica, tipo_entrega)
    endereco_validado = _validar_endereco(tipo_entrega, endereco)
    nome_validado = _validar_nome_cliente(cliente_nome)
    telefone_validado = _normalizar_telefone(cliente_telefone)
    resumo = _calcular_resumo(
        unidade_publica,
        tipo_entrega,
        itens,
        endereco_validado,
        telefone_validado,
        cupom_codigo,
    )
    data_operacional = data_referencia or timezone.localdate(
        timezone=ZoneInfo(unidade_publica.fuso_horario)
    )

    pedido = Pedido.objetos.sem_escopo().create(
        unidade=unidade_publica,
        numero=_proximo_numero(unidade_publica, data_operacional),
        data_operacional=data_operacional,
        estado=EstadoPedido.CRIADO,
        tipo_entrega=tipo_entrega,
        cliente_nome=nome_validado,
        cliente_telefone=telefone_validado,
        lembrar_cliente=lembrar_cliente,
        endereco=endereco_validado,
        observacoes=observacoes.strip(),
        subtotal=resumo.subtotal,
        desconto=resumo.desconto,
        taxa_entrega=resumo.taxa_entrega,
        total=resumo.total,
        cupom_codigo_snapshot=resumo.cupom_codigo,
        desconto_primeira_compra=resumo.desconto_primeira_compra,
        tempo_estimado_min=resumo.tempo_estimado_min,
    )
    _persistir_itens(pedido, resumo.itens)
    EventoPedido.objects.create(
        pedido=pedido,
        tipo="pedido_criado",
        para_estado=EstadoPedido.CRIADO,
    )
    return pedido


def cotar_checkout(
    *, unidade, tipo_entrega, itens, endereco=None, cliente_telefone="", cupom_codigo=""
):
    validar_disponibilidade_cardapio(unidade)
    _validar_tipo_atendimento(unidade, tipo_entrega)
    endereco_validado = _validar_endereco(tipo_entrega, endereco)
    telefone = (
        _normalizar_telefone(cliente_telefone)
        if cliente_telefone or cupom_codigo
        else ""
    )
    return _calcular_resumo(
        unidade, tipo_entrega, itens, endereco_validado, telefone, cupom_codigo
    )


def validar_disponibilidade_cardapio(unidade: Unidade) -> None:
    estado = calcular_estado_cardapio(unidade)
    if estado == EstadoCardapio.FECHADO:
        raise TipoAtendimentoIndisponivel("A unidade está fechada para novos pedidos.")
    if estado == EstadoCardapio.PAUSADO:
        raise TipoAtendimentoIndisponivel("O delivery está pausado no momento.")


def _calcular_resumo(unidade, tipo_entrega, itens, endereco, telefone, cupom_codigo):
    itens_calculados = _calcular_itens(unidade, itens)
    subtotal = sum((item.total for item in itens_calculados), start=ZERO)
    codigo = cupom_codigo.strip().upper()
    promocional = _obter_cupom(unidade, codigo, telefone)
    frete_gratis = bool(promocional and promocional.frete_gratis)
    if frete_gratis and tipo_entrega != TipoEntrega.ENTREGA:
        raise CupomInvalido("Este cupom é válido apenas para entrega.")
    desconto, codigo_aplicado, primeira_compra = _calcular_desconto(
        unidade, telefone, codigo, subtotal, promocional
    )
    taxa_entrega, tempo = _calcular_entrega(unidade, tipo_entrega, subtotal, endereco)
    resumo = ResumoCheckout(
        itens_calculados,
        subtotal,
        desconto,
        ZERO if frete_gratis else taxa_entrega,
        tempo,
        codigo if frete_gratis else codigo_aplicado,
        primeira_compra,
        frete_gratis,
    )
    if max(resumo.total, resumo.subtotal) > Decimal("999999.99"):
        raise ItemPedidoInvalido("O total excede o limite monetário do pedido.")
    return resumo


def _obter_cupom(unidade, codigo, telefone):
    promocional = None
    if codigo:
        promocional = (
            CupomPromocional.objetos.por_unidade(unidade)
            .filter(codigo=codigo, ativo=True)
            .first()
        )
        if promocional is None and codigo.startswith("BELO-"):
            from marketing.servicos import beneficio

            promocional = beneficio(unidade, codigo, telefone)
        if promocional is None and codigo != unidade.codigo_cupom_primeira_compra:
            raise CupomInvalido("Cupom inválido para esta unidade.")

    return promocional


def _calcular_desconto(unidade, telefone, codigo, subtotal, promocional):
    legado = bool(codigo and promocional is None)
    desconto_promocional = (
        _desconto_percentual(subtotal, promocional.percentual)
        if promocional and not promocional.frete_gratis
        else ZERO
    )
    if telefone and (unidade.desconto_primeira_compra_automatico or legado):
        if _pode_usar_desconto_primeira_compra(unidade, telefone):
            desconto_inicial = _desconto_percentual(
                subtotal, PERCENTUAL_CUPOM_PRIMEIRA_COMPRA
            )
            if desconto_inicial and desconto_inicial >= desconto_promocional:
                return desconto_inicial, codigo if legado else "", True
        elif legado:
            raise CupomInvalido(
                "O cupom é exclusivo da primeira compra e já está em uso "
                "ou foi utilizado."
            )
    return desconto_promocional, codigo if desconto_promocional else "", False


def _pode_usar_desconto_primeira_compra(unidade, telefone):
    pedidos = Pedido.objetos.por_unidade(unidade).filter(cliente_telefone=telefone)
    return not pedidos.filter(
        Q(pagamentos__estado__in=(EstadoPagamento.APROVADO, EstadoPagamento.ESTORNADO))
        | Q(
            desconto_primeira_compra=True,
            estado=EstadoPedido.CRIADO,
            pagamentos__estado=EstadoPagamento.PENDENTE,
        )
    ).exists()


def _desconto_percentual(subtotal, percentual):
    centavo = Decimal("0.01")
    desconto = (subtotal * percentual / 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return min(desconto, max(ZERO, subtotal - centavo))


@transaction.atomic
def confirmar_pagamento(
    *,
    pedido_id: int,
    unidade: Unidade,
    valor_pago: Decimal,
    referencia_pagamento: str,
) -> Pedido:
    """Confirma um pedido cujo pagamento foi aprovado.

    Chamada 1 do contrato de conciliação. Quem transiciona o pedido é sempre este
    módulo; `pagamentos` nunca o faz.
    """
    pedido = _bloquear_pedido(pedido_id, unidade)

    if pedido.estado != EstadoPedido.CRIADO:
        raise PedidoNaoAguardaPagamento(
            f"O pedido {pedido.numero} não está aguardando pagamento."
        )
    if valor_pago != pedido.total:
        raise ValorPagoDivergente(
            f"O valor pago {valor_pago} não corresponde ao total {pedido.total}."
        )

    _alterar_estado_e_registrar_evento(
        pedido=pedido,
        para_estado=EstadoPedido.CONFIRMADO,
        ator=None,
        tipo_evento="pagamento_confirmado",
        detalhes={
            "referencia_pagamento": referencia_pagamento,
            "valor_pago": str(valor_pago),
        },
    )
    # A configuração vigente é consultada na confirmação, inclusive no worker.
    unidade.refresh_from_db(fields=["aceite_automatico", "impressao_automatica"])
    if unidade.aceite_automatico:
        _registrar_aceite(pedido, unidade, None, "aceite_automatico")
    if pedido.contato_whatsapp_id:
        transaction.on_commit(
            partial(agendar_mensagens_pagamento, pedido.id), robust=True
        )
    return pedido


@transaction.atomic
def cancelar_por_pagamento_expirado(*, pedido_id: int, unidade: Unidade) -> Pedido:
    """Cancela um pedido que ficou sem nenhuma cobrança viva.

    Chamada 3 do contrato de conciliação, disparada pela tarefa de expiração.
    """
    pedido = _bloquear_pedido(pedido_id, unidade)

    if pedido.estado != EstadoPedido.CRIADO:
        raise PedidoNaoAguardaPagamento(
            f"O pedido {pedido.numero} não está aguardando pagamento."
        )

    _alterar_estado_e_registrar_evento(
        pedido=pedido,
        para_estado=EstadoPedido.CANCELADO,
        ator=None,
        tipo_evento="pagamento_expirado",
        detalhes={"motivo": "Nenhum pagamento pendente ou aprovado."},
    )
    return pedido


def _validar_unidade(unidade: Unidade) -> Unidade:
    try:
        unidade_publica = obter_unidade_publica(unidade.slug)
    except RecursoPublicoNaoEncontrado as erro:
        raise TipoAtendimentoIndisponivel(
            "A unidade informada não está disponível para pedidos."
        ) from erro

    if unidade_publica.id != unidade.id:
        raise TipoAtendimentoIndisponivel(
            "A unidade informada não está disponível para pedidos."
        )
    return unidade_publica


def _validar_tipo_atendimento(unidade: Unidade, tipo_entrega: str) -> None:
    if tipo_entrega == TipoEntrega.ENTREGA and not unidade.aceita_entrega:
        raise TipoAtendimentoIndisponivel(
            "A entrega não está disponível nesta unidade."
        )
    if tipo_entrega == TipoEntrega.RETIRADA and not unidade.aceita_retirada:
        raise TipoAtendimentoIndisponivel(
            "A retirada não está disponível nesta unidade."
        )
    if tipo_entrega not in TipoEntrega.values:
        raise TipoAtendimentoIndisponivel("O tipo de atendimento é inválido.")


def _validar_endereco(tipo_entrega: str, endereco: dict | None) -> dict[str, str]:
    if tipo_entrega == TipoEntrega.RETIRADA:
        return {}
    if not isinstance(endereco, dict):
        raise EnderecoEntregaInvalido("O endereço completo é obrigatório para entrega.")

    if CAMPOS_OBRIGATORIOS_ENDERECO - endereco.keys():
        raise EnderecoEntregaInvalido("O endereço completo é obrigatório para entrega.")
    if endereco.keys() - LIMITES_ENDERECO.keys():
        raise EnderecoEntregaInvalido("O endereço contém campos não reconhecidos.")

    endereco_normalizado = {}
    for campo, valor in endereco.items():
        if not isinstance(valor, str) or not valor.isprintable():
            raise EnderecoEntregaInvalido(
                f"O campo {campo} deve ser um texto sem caracteres de controle."
            )
        texto = valor.strip()
        if campo in CAMPOS_OBRIGATORIOS_ENDERECO and not texto:
            raise EnderecoEntregaInvalido(
                "O endereço completo é obrigatório para entrega."
            )
        if len(texto) > LIMITES_ENDERECO[campo]:
            raise EnderecoEntregaInvalido(
                f"O campo {campo} deve ter até {LIMITES_ENDERECO[campo]} caracteres."
            )
        endereco_normalizado[campo] = texto

    if not re.fullmatch(r"[0-9]{5}-?[0-9]{3}", endereco_normalizado["cep"]):
        raise EnderecoEntregaInvalido("Informe um CEP válido com oito dígitos.")
    return endereco_normalizado


def _validar_nome_cliente(nome: str) -> str:
    nome_normalizado = nome.strip()
    if not nome_normalizado:
        raise DadosClienteInvalidos("O nome do cliente é obrigatório.")
    return nome_normalizado


def _normalizar_telefone(telefone: str) -> str:
    digitos = re.sub(r"\D", "", telefone)
    if len(digitos) in {10, 11}:
        digitos = f"55{digitos}"
    if not 10 <= len(digitos) <= 15:
        raise DadosClienteInvalidos("O telefone do cliente é inválido.")
    return f"+{digitos}"


def _calcular_itens(
    unidade: Unidade,
    itens_solicitados: list[ItemSolicitado],
) -> tuple[ItemCalculado, ...]:
    if not itens_solicitados:
        raise ItemPedidoInvalido("O pedido deve possuir pelo menos um produto.")

    return tuple(
        _calcular_item(unidade, item_solicitado)
        for item_solicitado in itens_solicitados
    )


def _calcular_item(unidade: Unidade, item: ItemSolicitado) -> ItemCalculado:
    if item.quantidade < 1:
        raise ItemPedidoInvalido("A quantidade do produto deve ser positiva.")

    try:
        produto = obter_produto_publico(unidade.slug, item.produto_id)
    except RecursoPublicoNaoEncontrado as erro:
        raise ItemPedidoInvalido(
            "O produto não pertence ao cardápio disponível da unidade."
        ) from erro

    if not produto.venda_avulsa:
        raise ItemPedidoInvalido("Este produto não permite venda avulsa.")

    adicionais = _validar_adicionais(produto, item.adicionais_ids)
    preco_base = produto.preco_vigente
    if produto.percentual_desconto_combo is not None:
        opcoes = [escolha.adicional for escolha in adicionais]
        if not any(opcao.preco_avulso is not None for opcao in opcoes):
            raise SelecaoAdicionaisInvalida("Escolha ao menos um produto para o combo.")
        preco_base = preco_base_combo_percentual(
            opcoes, produto.percentual_desconto_combo
        )
    valor_unitario = preco_base + sum(
        (adicional.adicional.acrescimo_preco for adicional in adicionais),
        start=ZERO,
    )
    return ItemCalculado(
        produto=produto,
        preco_base=preco_base,
        quantidade=item.quantidade,
        adicionais=adicionais,
        observacao=item.observacao.strip(),
        total=valor_unitario * item.quantidade,
    )


def _validar_adicionais(
    produto: Produto,
    adicionais_ids: tuple[int, ...],
) -> tuple[AdicionalCalculado, ...]:
    if len(adicionais_ids) != len(set(adicionais_ids)):
        raise SelecaoAdicionaisInvalida(
            "Um adicional duplicado não pode ser selecionado."
        )

    adicionais_por_id = {
        adicional.id: adicional
        for grupo in produto.grupos_publicos
        for adicional in grupo.adicionais_publicos
    }
    ids_desconhecidos = set(adicionais_ids) - adicionais_por_id.keys()
    if ids_desconhecidos:
        raise SelecaoAdicionaisInvalida(
            "Há adicional indisponível ou pertencente a outro produto."
        )

    ids_selecionados = set(adicionais_ids)
    for grupo in produto.grupos_publicos:
        quantidade = sum(
            adicional.id in ids_selecionados for adicional in grupo.adicionais_publicos
        )
        if quantidade < grupo.minimo_selecoes:
            raise SelecaoAdicionaisInvalida(
                f'O grupo "{grupo.nome}" exige o mínimo de '
                f"{grupo.minimo_selecoes} seleção(ões)."
            )
        if quantidade > grupo.maximo_selecoes:
            raise SelecaoAdicionaisInvalida(
                f'O grupo "{grupo.nome}" permite no máximo '
                f"{grupo.maximo_selecoes} seleção(ões)."
            )

    return tuple(
        AdicionalCalculado(adicionais_por_id[adicional_id])
        for adicional_id in adicionais_ids
    )


def _calcular_entrega(unidade, tipo_entrega, subtotal, endereco):
    if (
        tipo_entrega != TipoEntrega.ENTREGA
        or unidade.modo_frete != ModoFrete.POR_DISTANCIA
    ):
        return _calcular_taxa_entrega(
            unidade, tipo_entrega, subtotal
        ), _obter_tempo_estimado(unidade, tipo_entrega)

    try:
        from .servicos_ifood import distancia_para_frete

        metros = distancia_para_frete(unidade, endereco)
        if metros is None:
            metros = distancia_por_trajeto(unidade.endereco, endereco)
        distancia = Decimal(metros) / 1000
    except TrajetoNaoEncontrado as erro:
        raise EnderecoEntregaInvalido(str(erro)) from erro
    try:
        faixas = sorted(
            unidade.faixas_distancia, key=lambda faixa: Decimal(faixa["ate_km"])
        )
        for faixa in faixas:
            if distancia <= Decimal(faixa["ate_km"]):
                taxa = Decimal(faixa["valor"])
                if not taxa.is_finite() or taxa < ZERO:
                    raise ValueError
                regra = unidade.frete_gratis_condicionado
                frete_gratis = unidade.frete_gratis_distancia or (
                    regra is not None
                    and distancia <= Decimal(regra["ate_km"])
                    and subtotal > Decimal(regra["acima_subtotal"])
                )
                return (ZERO if frete_gratis else taxa), faixa["tempo_minutos"]
    except (InvalidOperation, KeyError, TypeError, ValueError) as erro:
        raise ConfiguracaoFreteInvalida(
            "A tabela de distância da unidade é inválida."
        ) from erro
    raise EnderecoEntregaInvalido("O endereço está fora da área de entrega da unidade.")


def _calcular_taxa_entrega(
    unidade: Unidade,
    tipo_entrega: str,
    subtotal: Decimal,
) -> Decimal:
    if tipo_entrega == TipoEntrega.RETIRADA or unidade.modo_frete == ModoFrete.GRATIS:
        return ZERO
    if unidade.modo_frete == ModoFrete.FIXO:
        if unidade.valor_frete < ZERO:
            raise ConfiguracaoFreteInvalida(
                "O valor do frete fixo da unidade é inválido."
            )
        return unidade.valor_frete
    if unidade.modo_frete == ModoFrete.POR_FAIXA:
        return _calcular_frete_por_faixa(unidade.faixas_frete, subtotal)
    raise ConfiguracaoFreteInvalida("O modo de frete da unidade é inválido.")


def _calcular_frete_por_faixa(faixas: list[dict], subtotal: Decimal) -> Decimal:
    try:
        faixas_ordenadas = sorted(
            (
                (Decimal(str(faixa["ate_subtotal"])), Decimal(str(faixa["valor"])))
                for faixa in faixas
            ),
            key=lambda faixa: faixa[0],
        )
    except (InvalidOperation, KeyError, TypeError) as erro:
        raise ConfiguracaoFreteInvalida(
            "As faixas de frete da unidade são inválidas."
        ) from erro

    if any(
        not limite.is_finite() or not valor.is_finite() or limite < ZERO or valor < ZERO
        for limite, valor in faixas_ordenadas
    ):
        raise ConfiguracaoFreteInvalida("As faixas de frete da unidade são inválidas.")

    for limite_subtotal, valor in faixas_ordenadas:
        if subtotal <= limite_subtotal:
            return valor
    raise ConfiguracaoFreteInvalida(
        "Nenhuma faixa de frete atende ao subtotal calculado."
    )


def _obter_tempo_estimado(unidade: Unidade, tipo_entrega: str) -> int:
    if tipo_entrega == TipoEntrega.ENTREGA:
        return unidade.tempo_estimado_entrega_min
    return unidade.tempo_estimado_retirada_min


def _proximo_numero(unidade: Unidade, data_operacional: date) -> str:
    sequencia, _ = SequenciaPedido.objects.select_for_update().get_or_create(
        unidade=unidade,
        data=data_operacional,
    )
    sequencia.ultimo_numero += 1
    sequencia.save(update_fields=["ultimo_numero"])
    return f"{unidade.slug.upper()}-{sequencia.ultimo_numero:03d}"


def _persistir_itens(
    pedido: Pedido,
    itens_calculados: tuple[ItemCalculado, ...],
) -> None:
    for item_calculado in itens_calculados:
        item = ItemPedido.objects.create(
            pedido=pedido,
            produto=item_calculado.produto,
            nome_snapshot=item_calculado.produto.nome,
            categoria_nome_snapshot=item_calculado.produto.categoria.nome,
            preco_unitario_snapshot=item_calculado.preco_base,
            quantidade=item_calculado.quantidade,
            observacao=item_calculado.observacao,
        )
        AdicionalItemPedido.objects.bulk_create(
            [
                AdicionalItemPedido(
                    item=item,
                    adicional=adicional_calculado.adicional,
                    nome_snapshot=adicional_calculado.adicional.nome_exibido,
                    acrescimo_preco_snapshot=(
                        adicional_calculado.adicional.acrescimo_preco
                    ),
                )
                for adicional_calculado in item_calculado.adicionais
            ]
        )


def _bloquear_pedido(pedido_id: int, unidade: Unidade) -> Pedido:
    try:
        return Pedido.objetos.por_unidade(unidade).select_for_update().get(id=pedido_id)
    except Pedido.DoesNotExist as erro:
        raise PedidoOperacionalNaoEncontrado("Pedido não encontrado.") from erro


def _validar_rota_de_entrega(pedido: Pedido, para_estado: str) -> None:
    # A saída é o que avisa o cliente de entrega; pulá-la o deixaria sem notícia.
    entrega = pedido.tipo_entrega == TipoEntrega.ENTREGA
    if entrega and (pedido.estado, para_estado) == (
        EstadoPedido.PRONTO,
        EstadoPedido.CONCLUIDO,
    ):
        raise TransicaoPedidoInvalida(
            "Pedido de entrega precisa passar por saiu para entrega."
        )
    if not entrega and para_estado == EstadoPedido.SAIU_PARA_ENTREGA:
        raise TransicaoPedidoInvalida("Pedido de retirada não sai para entrega.")


def _validar_permissao_operacional(
    ator: Usuario,
    unidade: Unidade,
    papeis_permitidos: frozenset[str],
) -> None:
    possui_vinculo = VinculoUsuarioUnidade.objects.filter(
        usuario_id=ator.pk,
        usuario__is_active=True,
        unidade=unidade,
        ativo=True,
        papel__in=papeis_permitidos,
    ).exists()
    if not possui_vinculo:
        raise PermissaoOperacionalNegada(
            "O usuário não possui permissão ativa para operar esta unidade."
        )


def _alterar_estado_e_registrar_evento(
    *,
    pedido: Pedido,
    para_estado: str,
    ator: Usuario | None,
    tipo_evento: str,
    detalhes: dict | None = None,
) -> EventoPedido:
    de_estado = pedido.estado
    pedido.estado = para_estado
    pedido.save(update_fields=["estado", "atualizado_em"])

    if para_estado == EstadoPedido.EM_PREPARO:
        from .servicos_ifood import agendar_entrega_ifood

        agendar_entrega_ifood(pedido)
    return EventoPedido.objects.create(
        pedido=pedido,
        tipo=tipo_evento,
        de_estado=de_estado,
        para_estado=para_estado,
        ator=ator,
        detalhes=detalhes or {},
    )
