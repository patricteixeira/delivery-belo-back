import uuid
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from pedidos.models import (
    ComandaImpressao,
    EstadoPedido,
    ItemPedido,
    Pedido,
    TipoEntrega,
)
from pedidos.servicos import TransicaoPedidoInvalida, transicionar_pedido
from pedidos.servicos_ajustes import ajustar_item_pago
from unidades.models import PapelUsuarioUnidade, Unidade, VinculoUsuarioUnidade

pytestmark = pytest.mark.django_db


@pytest.fixture
def unidade() -> Unidade:
    return Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )


def _criar_pedido(unidade: Unidade, estado: str, tipo_entrega: str) -> Pedido:
    proximo_numero = Pedido.objetos.por_unidade(unidade).count() + 1
    return Pedido.objetos.sem_escopo().create(
        unidade=unidade,
        numero=f"{unidade.slug.upper()}-{proximo_numero:03d}",
        data_operacional=date(2026, 10, 21),
        estado=estado,
        tipo_entrega=tipo_entrega,
        cliente_nome="Cliente",
        cliente_telefone="+5531999999999",
        endereco={"logradouro": "Rua A", "numero": "1"}
        if tipo_entrega == TipoEntrega.ENTREGA
        else {},
        subtotal=Decimal("10.00"),
        desconto=Decimal("0.00"),
        taxa_entrega=Decimal("0.00"),
        total=Decimal("10.00"),
        tempo_estimado_min=40,
    )


def _criar_operador(unidade: Unidade, papel: str):
    usuario = get_user_model().objects.create_user(
        username=f"operador-{papel}-{VinculoUsuarioUnidade.objects.count()}"
    )
    VinculoUsuarioUnidade.objects.create(usuario=usuario, unidade=unidade, papel=papel)
    return usuario


def _transicionar(pedido: Pedido, para_estado: str, ator) -> Pedido:
    return transicionar_pedido(
        pedido_id=pedido.id,
        unidade=pedido.unidade,
        para_estado=para_estado,
        ator=ator,
    )


def test_entrega_passa_por_saiu_antes_de_concluir(unidade):
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)
    pedido = _criar_pedido(unidade, EstadoPedido.PRONTO, TipoEntrega.ENTREGA)

    saiu = _transicionar(pedido, EstadoPedido.SAIU_PARA_ENTREGA, atendente)
    entregue = _transicionar(pedido, EstadoPedido.CONCLUIDO, atendente)

    assert saiu.estado == EstadoPedido.SAIU_PARA_ENTREGA
    assert entregue.estado == EstadoPedido.CONCLUIDO
    eventos = list(pedido.eventos.order_by("id"))
    assert [(e.tipo, e.de_estado, e.para_estado) for e in eventos] == [
        ("estado_alterado", EstadoPedido.PRONTO, EstadoPedido.SAIU_PARA_ENTREGA),
        ("estado_alterado", EstadoPedido.SAIU_PARA_ENTREGA, EstadoPedido.CONCLUIDO),
    ]


def test_entrega_nao_conclui_direto_do_pronto(unidade):
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)
    pedido = _criar_pedido(unidade, EstadoPedido.PRONTO, TipoEntrega.ENTREGA)

    with pytest.raises(TransicaoPedidoInvalida, match="saiu para entrega"):
        _transicionar(pedido, EstadoPedido.CONCLUIDO, atendente)

    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.PRONTO


def test_retirada_nao_pode_sair_para_entrega(unidade):
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)
    pedido = _criar_pedido(unidade, EstadoPedido.PRONTO, TipoEntrega.RETIRADA)

    with pytest.raises(TransicaoPedidoInvalida):
        _transicionar(pedido, EstadoPedido.SAIU_PARA_ENTREGA, atendente)


def test_retirada_conclui_direto_do_pronto(unidade):
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)
    pedido = _criar_pedido(unidade, EstadoPedido.PRONTO, TipoEntrega.RETIRADA)

    assert (
        _transicionar(pedido, EstadoPedido.CONCLUIDO, atendente).estado
        == EstadoPedido.CONCLUIDO
    )


def test_atendente_marca_pronto(unidade):
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)
    pedido = _criar_pedido(unidade, EstadoPedido.EM_PREPARO, TipoEntrega.ENTREGA)

    assert (
        _transicionar(pedido, EstadoPedido.PRONTO, atendente).estado
        == EstadoPedido.PRONTO
    )


def test_saida_com_comanda_corrigida_pendente_depende_da_impressao_ativa(unidade):
    unidade.impressao_automatica = True
    unidade.save(update_fields=["impressao_automatica"])
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)
    pedido = _criar_pedido(unidade, EstadoPedido.PRONTO, TipoEntrega.ENTREGA)
    ComandaImpressao.objetos.sem_escopo().create(
        unidade=unidade, pedido=pedido, revisao=2
    )

    with pytest.raises(TransicaoPedidoInvalida, match="comanda corrigida"):
        _transicionar(pedido, EstadoPedido.SAIU_PARA_ENTREGA, atendente)
    unidade.impressao_automatica = False
    unidade.save(update_fields=["impressao_automatica"])
    assert _transicionar(pedido, EstadoPedido.SAIU_PARA_ENTREGA, atendente).estado == (
        EstadoPedido.SAIU_PARA_ENTREGA
    )


def test_fila_inclui_pedidos_que_sairam(unidade):
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)
    pedido = _criar_pedido(unidade, EstadoPedido.SAIU_PARA_ENTREGA, TipoEntrega.ENTREGA)
    cliente = Client()
    cliente.force_login(atendente)
    rota = "/api/administracao/unidades/bh/pedidos/"

    fila = cliente.get(rota)
    filtrada = cliente.get(rota, {"estado": EstadoPedido.SAIU_PARA_ENTREGA})

    assert fila.status_code == 200
    assert [p["id"] for p in fila.json()["pedidos"]] == [pedido.id]
    assert filtrada.status_code == 200
    assert [p["id"] for p in filtrada.json()["pedidos"]] == [pedido.id]


def test_ajuste_de_item_pago_recusado_depois_da_saida(unidade):
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    pedido = _criar_pedido(unidade, EstadoPedido.SAIU_PARA_ENTREGA, TipoEntrega.ENTREGA)
    item = ItemPedido.objects.create(
        pedido=pedido,
        nome_snapshot="Pão de Queijo",
        preco_unitario_snapshot=Decimal("10.00"),
        quantidade=1,
    )

    with pytest.raises(TransicaoPedidoInvalida, match="antes da entrega"):
        ajustar_item_pago(
            unidade=unidade,
            pedido_id=pedido.id,
            item_id=item.id,
            ator=gerente,
            entrada={"chave": uuid.uuid4(), "contato_confirmado": True},
        )
