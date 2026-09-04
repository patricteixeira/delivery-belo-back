from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.utils import timezone

from pagamentos.models import EstadoPagamento, MetodoPagamento, Pagamento
from pagamentos.servicos import PedidoNaoAceitaCobranca, criar_cobranca_pix
from pedidos.models import EstadoPedido, Pedido
from unidades.models import Unidade


def criar_unidade(slug: str) -> Unidade:
    return Unidade.objects.create(nome=f"Casa {slug}", slug=slug)


def criar_pedido_simples(unidade: Unidade, total: str = "50.00") -> Pedido:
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


def criar_pagamento(unidade: Unidade, pedido: Pedido, **extras) -> Pagamento:
    padroes = {
        "unidade": unidade,
        "pedido": pedido,
        "estado": EstadoPagamento.PENDENTE,
        "metodo": MetodoPagamento.PIX,
        "valor": pedido.total,
        "identificador_gateway": f"cobranca-{pedido.numero}",
        "codigo_copia_e_cola": "00020126...",
        "expira_em": timezone.now() + timedelta(minutes=30),
    }
    return Pagamento.objetos.sem_escopo().create(**{**padroes, **extras})


@pytest.mark.django_db
def test_pagamento_nasce_pendente_e_guarda_o_valor_do_pedido() -> None:
    unidade = criar_unidade("bh-pag")
    pedido = criar_pedido_simples(unidade)

    pagamento = criar_pagamento(unidade, pedido)

    assert pagamento.estado == EstadoPagamento.PENDENTE
    assert pagamento.valor == Decimal("50.00")
    assert pagamento.aprovado_em is None
    assert pagamento.estornado_em is None


@pytest.mark.django_db
def test_pagamento_de_uma_unidade_nao_aparece_em_outra() -> None:
    unidade_bh = criar_unidade("bh-escopo")
    unidade_sp = criar_unidade("sp-escopo")
    pagamento_bh = criar_pagamento(unidade_bh, criar_pedido_simples(unidade_bh))

    assert list(Pagamento.objetos.por_unidade(unidade_bh)) == [pagamento_bh]
    assert list(Pagamento.objetos.por_unidade(unidade_sp)) == []


@pytest.mark.django_db
def test_identificador_do_gateway_e_unico() -> None:
    unidade = criar_unidade("bh-unico")
    pedido = criar_pedido_simples(unidade)
    criar_pagamento(unidade, pedido)

    with pytest.raises(IntegrityError):
        criar_pagamento(unidade, pedido)


@pytest.mark.django_db
def test_pagamento_recusa_pedido_de_outra_unidade() -> None:
    unidade_bh = criar_unidade("bh-mistura")
    unidade_sp = criar_unidade("sp-mistura")
    pedido_sp = criar_pedido_simples(unidade_sp)

    pagamento = Pagamento(
        unidade=unidade_bh,
        pedido=pedido_sp,
        estado=EstadoPagamento.PENDENTE,
        metodo=MetodoPagamento.PIX,
        valor=pedido_sp.total,
        identificador_gateway="cobranca-x",
        expira_em=timezone.now() + timedelta(minutes=30),
    )

    # A unicidade e as constraints consultam pelo manager com escopo, que proíbe
    # consulta sem unidade. O que se verifica aqui é o `clean` do modelo.
    with pytest.raises(ValidationError, match="pedido"):
        pagamento.full_clean(validate_unique=False, validate_constraints=False)


@pytest.mark.django_db
def test_um_pedido_aceita_varios_pagamentos() -> None:
    unidade = criar_unidade("bh-varios")
    pedido = criar_pedido_simples(unidade)

    criar_pagamento(
        unidade,
        pedido,
        estado=EstadoPagamento.EXPIRADO,
        identificador_gateway="cobranca-1",
    )
    criar_pagamento(unidade, pedido, identificador_gateway="cobranca-2")

    assert Pagamento.objetos.por_unidade(unidade).count() == 2


@pytest.mark.django_db
def test_criar_cobranca_gera_pagamento_pendente_com_o_total_do_pedido() -> None:
    unidade = criar_unidade("bh-cobranca")
    pedido = criar_pedido_simples(unidade, total="87.00")

    pagamento = criar_cobranca_pix(pedido)

    assert pagamento.estado == EstadoPagamento.PENDENTE
    assert pagamento.valor == Decimal("87.00")
    assert pagamento.unidade == unidade
    assert pagamento.codigo_copia_e_cola
    assert pagamento.expira_em > timezone.now()


@pytest.mark.django_db
def test_criar_cobranca_recusa_pedido_que_nao_esta_criado() -> None:
    unidade = criar_unidade("bh-recusa")
    pedido = criar_pedido_simples(unidade)
    pedido.estado = EstadoPedido.CONFIRMADO
    pedido.save(update_fields=["estado"])

    with pytest.raises(PedidoNaoAceitaCobranca):
        criar_cobranca_pix(pedido)


@pytest.mark.django_db
def test_criar_cobranca_recusa_pedido_com_cobranca_viva() -> None:
    unidade = criar_unidade("bh-viva")
    pedido = criar_pedido_simples(unidade)
    criar_cobranca_pix(pedido)

    with pytest.raises(PedidoNaoAceitaCobranca, match="cobrança"):
        criar_cobranca_pix(pedido)
