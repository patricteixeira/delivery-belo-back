from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.contrib.postgres.aggregates import ArrayAgg
from django.db.models import Count, DecimalField, F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce, TruncDate

from pagamentos.gateway import ambiente_pagamento_ativo
from pagamentos.models import EstadoPagamento, Pagamento
from pedidos.models import AdicionalItemPedido, ItemPedido
from unidades.models import PapelUsuarioUnidade, Unidade
from unidades.servicos import PermissaoUnidadeNegada

ZERO = Decimal("0.00")
CENTAVO = Decimal("0.01")
CAMPOS_MONETARIOS = (
    "faturamento_confirmado",
    "subtotal_itens",
    "descontos",
    "taxas_entrega",
    "valor_estornado",
    "devolucoes_parciais",
)


class PeriodoFinanceiroInvalido(ValueError):
    pass


def validar_periodo(*, inicio: date, fim: date) -> None:
    if inicio > fim or (fim - inicio).days >= 366 or fim == date.max:
        raise PeriodoFinanceiroInvalido(
            "Informe um período de 1 a 366 dias, com início anterior ou igual ao fim."
        )


def _pagamentos_periodo(unidade: Unidade, inicio: date, fim: date):
    fuso = ZoneInfo(unidade.fuso_horario)
    return Pagamento.objetos.por_unidade(unidade).filter(
        ambiente_pagbank=ambiente_pagamento_ativo(),
        pedido__unidade=unidade,
        aprovado_em__gte=datetime.combine(inicio, time.min, tzinfo=fuso),
        aprovado_em__lt=datetime.combine(
            fim + timedelta(days=1), time.min, tzinfo=fuso
        ),
        estado__in=(EstadoPagamento.APROVADO, EstadoPagamento.ESTORNADO),
    )


def _agregacoes():
    aprovados = Q(estado=EstadoPagamento.APROVADO)
    estornados = Q(estado=EstadoPagamento.ESTORNADO)
    return {
        "faturamento_confirmado": Sum(
            F("valor") - F("valor_devolvido"), filter=aprovados, default=ZERO
        ),
        "pedidos_validos": Count("id", filter=aprovados),
        "subtotal_itens": Sum("pedido__subtotal", filter=aprovados, default=ZERO),
        "descontos": Sum("pedido__desconto", filter=aprovados, default=ZERO),
        "taxas_entrega": Sum("pedido__taxa_entrega", filter=aprovados, default=ZERO),
        "devolucoes_parciais": Sum("valor_devolvido", filter=aprovados, default=ZERO),
        "valor_estornado": Sum("valor", filter=estornados, default=ZERO)
        + Sum("valor_devolvido", filter=aprovados, default=ZERO),
        "pedidos_estornados": Count("id", filter=estornados),
    }


def _resumo_vazio():
    return {
        **dict.fromkeys(CAMPOS_MONETARIOS, ZERO),
        "pedidos_validos": 0,
        "pedidos_estornados": 0,
    }


def _formatar_resumo(resumo):
    quantidade = resumo["pedidos_validos"]
    ticket = resumo["faturamento_confirmado"] / quantidade if quantidade else ZERO
    return {
        **resumo,
        **{campo: f"{resumo[campo]:.2f}" for campo in CAMPOS_MONETARIOS},
        "ticket_medio": f"{ticket.quantize(CENTAVO, rounding=ROUND_HALF_UP):.2f}",
    }


def _somar_resumos(resumos):
    total = _resumo_vazio()
    for resumo in resumos:
        for campo in total:
            total[campo] += resumo[campo]
    return total


def _itens_vendidos(unidade, pedidos_ids):
    # Subconsulta por item impede que dois adicionais multipliquem a quantidade.
    dinheiro = DecimalField(max_digits=18, decimal_places=2)
    adicionais = (
        AdicionalItemPedido.objects.filter(item_id=OuterRef("pk"))
        .order_by()
        .values("item_id")
        .annotate(total=Sum("acrescimo_preco_snapshot"))
        .values("total")
    )
    return ItemPedido.objects.filter(
        pedido__unidade=unidade,
        pedido_id__in=pedidos_ids,
    ).annotate(
        valor_item=(
            F("preco_unitario_snapshot")
            + Coalesce(Subquery(adicionais, output_field=dinheiro), ZERO)
        )
        * F("quantidade")
    )


def _agrupar_itens(itens, campo, limite=None):
    grupos = (
        itens.order_by()
        .values(campo)
        .annotate(quantidade=Sum("quantidade"), valor_itens=Sum("valor_item"))
        .order_by("-quantidade", campo)
    )
    return [
        {
            "nome": grupo[campo] or "Categoria não registrada",
            "quantidade": grupo["quantidade"],
            "valor_itens": f"{grupo['valor_itens']:.2f}",
        }
        for grupo in grupos[:limite]
    ]


def consultar_financeiro(*, unidade: Unidade, inicio: date, fim: date) -> dict:
    validar_periodo(inicio=inicio, fim=fim)
    pagamentos = _pagamentos_periodo(unidade, inicio, fim)
    grupos = (
        pagamentos.order_by()
        .annotate(data=TruncDate("aprovado_em", tzinfo=ZoneInfo(unidade.fuso_horario)))
        .values("data")
        .annotate(
            **_agregacoes(),
            pedidos_validos_ids=ArrayAgg(
                "pedido_id", filter=Q(estado=EstadoPagamento.APROVADO), default=[]
            ),
        )
        .order_by("data")
    )
    por_dia = {grupo["data"]: grupo for grupo in grupos}
    # Congela a seleção junto aos totais, sem bloquear aprovações/estornos.
    # Os itens são snapshots imutáveis; mudanças posteriores entram na próxima leitura.
    pedidos_ids = [
        pedido_id
        for grupo in por_dia.values()
        for pedido_id in grupo.pop("pedidos_validos_ids")
    ]
    itens = _itens_vendidos(unidade, pedidos_ids)
    dias = [
        inicio + timedelta(days=indice) for indice in range((fim - inicio).days + 1)
    ]
    return {
        "unidade": {"slug": unidade.slug, "nome": unidade.nome},
        "periodo": {
            "inicio": inicio.isoformat(),
            "fim": fim.isoformat(),
            "fuso_horario": unidade.fuso_horario,
        },
        "dados_simulados": ambiente_pagamento_ativo() != "producao",
        "resumo": _formatar_resumo(_somar_resumos(por_dia.values())),
        "dias": [
            {
                **_formatar_resumo(por_dia.get(dia, _resumo_vazio())),
                "data": dia.isoformat(),
            }
            for dia in dias
        ],
        "produtos": _agrupar_itens(itens, "nome_snapshot", limite=20),
        "categorias": _agrupar_itens(itens, "categoria_nome_snapshot"),
    }


def comparar_unidades(*, ator, inicio: date, fim: date) -> dict:
    # A visão global permanece limitada aos vínculos admin_geral ativos do ator.
    unidades = Unidade.objects.filter(
        ativo=True,
        vinculos_usuarios__usuario=ator,
        vinculos_usuarios__usuario__is_active=True,
        vinculos_usuarios__ativo=True,
        vinculos_usuarios__papel=PapelUsuarioUnidade.ADMIN_GERAL,
    ).order_by("slug")
    if not unidades:
        raise PermissaoUnidadeNegada
    validar_periodo(inicio=inicio, fim=fim)
    linhas = []
    resumos = []
    for unidade in unidades:
        resumo = _pagamentos_periodo(unidade, inicio, fim).aggregate(**_agregacoes())
        resumos.append(resumo)
        linhas.append(
            {
                "unidade": {"slug": unidade.slug, "nome": unidade.nome},
                "fuso_horario": unidade.fuso_horario,
                "resumo": _formatar_resumo(resumo),
            }
        )
    return {
        "periodo": {"inicio": inicio.isoformat(), "fim": fim.isoformat()},
        "dados_simulados": ambiente_pagamento_ativo() != "producao",
        "resumo": _formatar_resumo(_somar_resumos(resumos)),
        "unidades": linhas,
    }
