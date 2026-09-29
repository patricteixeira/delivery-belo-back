from decimal import Decimal

import pytest
from django.utils import timezone

from pedidos.models import EstadoPedido, EventoPedido, Pedido
from pedidos.servicos import (
    PedidoNaoAguardaPagamento,
    ValorPagoDivergente,
    cancelar_por_pagamento_expirado,
    confirmar_pagamento,
)
from unidades.models import Unidade


def criar_unidade(slug: str) -> Unidade:
    return Unidade.objects.create(nome=f"Casa {slug}", slug=slug)


def criar_pedido(unidade: Unidade, total: str = "50.00") -> Pedido:
    return Pedido.objetos.sem_escopo().create(
        unidade=unidade,
        numero=f"{unidade.slug.upper()}-001",
        data_operacional=timezone.localdate(),
        estado=EstadoPedido.CRIADO,
        tipo_entrega="retirada",
        cliente_nome="Maria",
        cliente_telefone="31999990000",
        subtotal=Decimal(total),
        taxa_entrega=Decimal("0.00"),
        total=Decimal(total),
        tempo_estimado_min=20,
    )


@pytest.mark.django_db
def test_confirmar_pagamento_leva_o_pedido_de_criado_a_confirmado() -> None:
    unidade = criar_unidade("bh-conf")
    unidade.aceite_automatico = False
    unidade.save(update_fields=["aceite_automatico"])
    pedido = criar_pedido(unidade)

    confirmado = confirmar_pagamento(
        pedido_id=pedido.id,
        unidade=unidade,
        valor_pago=Decimal("50.00"),
        referencia_pagamento="falso-abc",
    )

    assert confirmado.estado == EstadoPedido.CONFIRMADO
    evento = EventoPedido.objects.get(tipo="pagamento_confirmado")
    assert evento.para_estado == EstadoPedido.CONFIRMADO
    assert evento.ator is None
    assert evento.detalhes["referencia_pagamento"] == "falso-abc"


@pytest.mark.django_db
def test_confirmar_pagamento_recusa_valor_diferente_do_total() -> None:
    unidade = criar_unidade("bh-valor")
    pedido = criar_pedido(unidade, total="50.00")

    with pytest.raises(ValorPagoDivergente, match=r"50\.00"):
        confirmar_pagamento(
            pedido_id=pedido.id,
            unidade=unidade,
            valor_pago=Decimal("49.00"),
            referencia_pagamento="falso-abc",
        )

    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CRIADO


@pytest.mark.django_db
def test_confirmar_pagamento_recusa_pedido_que_nao_espera_pagamento() -> None:
    unidade = criar_unidade("bh-estado")
    pedido = criar_pedido(unidade)
    pedido.estado = EstadoPedido.CONFIRMADO
    pedido.save(update_fields=["estado"])

    with pytest.raises(PedidoNaoAguardaPagamento):
        confirmar_pagamento(
            pedido_id=pedido.id,
            unidade=unidade,
            valor_pago=Decimal("50.00"),
            referencia_pagamento="falso-abc",
        )


@pytest.mark.django_db
def test_cancelar_por_expiracao_leva_de_criado_a_cancelado_com_ator_sistema() -> None:
    unidade = criar_unidade("bh-exp")
    pedido = criar_pedido(unidade)

    cancelado = cancelar_por_pagamento_expirado(pedido_id=pedido.id, unidade=unidade)

    assert cancelado.estado == EstadoPedido.CANCELADO
    evento = EventoPedido.objects.get(tipo="pagamento_expirado")
    assert evento.ator is None
    assert evento.detalhes["motivo"] == "Nenhum pagamento pendente ou aprovado."


@pytest.mark.django_db
def test_cancelar_por_expiracao_nao_toca_pedido_ja_confirmado() -> None:
    unidade = criar_unidade("bh-exp-conf")
    pedido = criar_pedido(unidade)
    pedido.estado = EstadoPedido.CONFIRMADO
    pedido.save(update_fields=["estado"])

    with pytest.raises(PedidoNaoAguardaPagamento):
        cancelar_por_pagamento_expirado(pedido_id=pedido.id, unidade=unidade)
