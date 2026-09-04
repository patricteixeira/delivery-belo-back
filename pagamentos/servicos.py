"""Toda a regra de negócio de pagamento (ADR-004)."""

from __future__ import annotations

from django.conf import settings
from django.db import transaction

from pedidos.models import EstadoPedido, Pedido

from .gateway import obter_gateway
from .models import EstadoPagamento, MetodoPagamento, Pagamento

ESTADOS_VIVOS = frozenset({EstadoPagamento.PENDENTE, EstadoPagamento.APROVADO})


class PedidoNaoAceitaCobranca(ValueError):
    pass


def criar_cobranca_pix(pedido: Pedido) -> Pagamento:
    """Abre uma cobrança Pix para um pedido que ainda espera pagamento."""
    if pedido.estado != EstadoPedido.CRIADO:
        raise PedidoNaoAceitaCobranca(
            "Só um pedido em criado aceita cobrança; este está "
            f"{pedido.get_estado_display().lower()}."
        )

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

    with transaction.atomic():
        return Pagamento.objetos.sem_escopo().create(
            unidade=pedido.unidade,
            pedido=pedido,
            estado=EstadoPagamento.PENDENTE,
            metodo=MetodoPagamento.PIX,
            valor=pedido.total,
            identificador_gateway=cobranca.identificador_gateway,
            codigo_copia_e_cola=cobranca.codigo_copia_e_cola,
            expira_em=cobranca.expira_em,
        )
