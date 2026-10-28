from datetime import date
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from pedidos.models import EstadoPedido, Pedido
from unidades.models import Unidade


@pytest.fixture
def pedido_bh():
    unidade = Unidade.objects.create(nome="Belô BH", slug="bh")
    return Pedido.objetos.por_unidade(unidade).create(
        unidade=unidade,
        numero="BH-001",
        data_operacional=date(2026, 9, 21),
        tipo_entrega="retirada",
        cliente_nome="Dado privado",
        cliente_telefone="31999999999",
        subtotal=Decimal("20.00"),
        total=Decimal("20.00"),
        tempo_estimado_min=30,
    )


@pytest.mark.django_db
@pytest.mark.parametrize("estado", EstadoPedido.values)
def test_consulta_anonima_reflete_estado_sem_expor_cliente(pedido_bh, estado):
    pedido_bh.estado = estado
    pedido_bh.save(update_fields=["estado"])

    resposta = APIClient(enforce_csrf_checks=True).get(
        f"/api/unidades/bh/pedidos/{pedido_bh.codigo_publico}/"
    )

    assert resposta.status_code == 200
    assert resposta.json()["estado"] == estado
    assert resposta.json()["numero"] == "BH-001"
    assert resposta.json()["pagamento"] is None
    assert set(resposta.json()) == {
        "codigo_publico",
        "numero",
        "estado",
        "tipo_entrega",
        "subtotal",
        "taxa_entrega",
        "total",
        "tempo_estimado_min",
        "pagamento",
        "whatsapp_vinculado",
    }
    assert "Dado privado" not in resposta.content.decode()
    assert "31999999999" not in resposta.content.decode()
    assert "no-store" in resposta["Cache-Control"]


@pytest.mark.django_db
def test_outra_unidade_token_inexistente_e_id_recebem_mesmo_404(pedido_bh):
    Unidade.objects.create(nome="Belô SP", slug="sp")
    cliente = APIClient()
    respostas = [
        cliente.get(f"/api/unidades/sp/pedidos/{pedido_bh.codigo_publico}/"),
        cliente.get("/api/unidades/bh/pedidos/inexistente/"),
        cliente.get(f"/api/unidades/bh/pedidos/{pedido_bh.id}/"),
    ]
    assert all(resposta.status_code == 404 for resposta in respostas)
    assert respostas[0].json() == respostas[1].json() == respostas[2].json()
    assert all("no-store" in resposta["Cache-Control"] for resposta in respostas)


@pytest.mark.django_db
def test_pedido_existente_continua_consultavel_com_casa_fechada(pedido_bh):
    pedido_bh.unidade.ativo = False
    pedido_bh.unidade.save(update_fields=["ativo"])
    resposta = APIClient().get(f"/api/unidades/bh/pedidos/{pedido_bh.codigo_publico}/")
    assert resposta.status_code == 200


@pytest.mark.django_db
def test_acompanhamento_nao_aceita_mutacao(pedido_bh):
    resposta = APIClient().post(
        f"/api/unidades/bh/pedidos/{pedido_bh.codigo_publico}/",
        {"estado": "concluido"},
        format="json",
    )
    assert resposta.status_code == 405
    pedido_bh.refresh_from_db()
    assert pedido_bh.estado == "criado"
