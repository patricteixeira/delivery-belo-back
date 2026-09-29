from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.db import connection
from rest_framework.test import APIClient

from cardapio.models import Categoria, Produto
from financeiro.servicos import consultar_financeiro
from pagamentos.models import CobrancaFalsa, Pagamento
from pedidos.models import Pedido
from tests.test_concorrencia_pagamentos import executar_simultaneamente
from unidades.models import Unidade


@pytest.fixture
def compra_bh(monkeypatch):
    cache.clear()
    monkeypatch.setattr(
        "unidades.servicos.timezone.now", lambda: datetime(2026, 9, 25, 15, tzinfo=UTC)
    )
    unidade = Unidade.objects.create(
        nome="BH",
        slug="bh",
        horarios_funcionamento=[{"dia_semana": 4, "abre": "08:00", "fecha": "22:00"}],
    )
    categoria = Categoria.objetos.por_unidade(unidade).create(
        unidade=unidade, nome="Café"
    )
    produto = Produto.objetos.por_unidade(unidade).create(
        unidade=unidade, categoria=categoria, nome="Espresso", preco=Decimal("10.00")
    )
    return unidade, {
        "slug_unidade": "bh",
        "tipo_entrega": "retirada",
        "cliente_nome": "Pessoa Teste",
        "cliente_telefone": "31999990000",
        "itens": [{"produto_id": produto.id, "quantidade": 2}],
        "chave_checkout": str(uuid4()),
        "total_conferido": "20.00",
    }


@pytest.mark.django_db
def test_reenvio_da_mesma_compra_nao_duplica_pedido_cobranca_ou_total(compra_bh):
    unidade, dados = compra_bh
    cliente = APIClient()
    primeira = cliente.post("/api/pedidos/", dados, format="json")
    segunda = cliente.post("/api/pedidos/", dados, format="json")
    assert primeira.status_code == segunda.status_code == 201
    assert primeira.json()["codigo_publico"] == segunda.json()["codigo_publico"]
    assert Pedido.objetos.por_unidade(unidade).count() == 1
    assert (
        Pagamento.objetos.por_unidade(unidade).count()
        == CobrancaFalsa.objects.count()
        == 1
    )


@pytest.mark.django_db
def test_mesma_chave_com_outra_compra_exige_nova_conferencia(compra_bh):
    unidade, dados = compra_bh
    cliente = APIClient()
    assert cliente.post("/api/pedidos/", dados, format="json").status_code == 201
    alterados = deepcopy(dados)
    alterados["itens"][0]["quantidade"] = 3
    resposta = cliente.post("/api/pedidos/", alterados, format="json")
    assert resposta.status_code == 409
    assert Pedido.objetos.por_unidade(unidade).count() == 1


@pytest.mark.django_db
def test_preco_diferente_do_conferido_preserva_carrinho_sem_criar_pedido(compra_bh):
    unidade, dados = compra_bh
    dados["total_conferido"] = "19.00"
    resposta = APIClient().post("/api/pedidos/", dados, format="json")
    assert resposta.status_code == 400
    assert not Pedido.objetos.por_unidade(unidade).exists()
    assert not CobrancaFalsa.objects.exists()


@pytest.mark.django_db
def test_simulacao_confirma_pedido_e_pagamento_uma_unica_vez(compra_bh, settings):
    settings.AMBIENTE_HOMOLOGACAO = True
    unidade, dados = compra_bh
    cliente = APIClient()
    criado = cliente.post("/api/pedidos/", dados, format="json").json()
    url = f"/api/unidades/bh/pedidos/{criado['codigo_publico']}/simular-pagamento/"
    assert Pagamento.objetos.por_unidade(unidade).get().aprovado_em is None
    primeira = cliente.post(url, {}, format="json")
    assert primeira.status_code == 200
    assert primeira.json()["estado"] == "em_preparo"
    assert primeira.json()["pagamento"]["estado"] == "aprovado"
    pagamento = Pagamento.objetos.por_unidade(unidade).get()
    assert pagamento.aprovado_em is not None
    assert cliente.post(url, {}, format="json").status_code == 200
    pagamento.refresh_from_db()
    assert Pagamento.objetos.por_unidade(unidade).count() == 1
    assert (
        Pedido.objetos.por_unidade(unidade)
        .get()
        .eventos.filter(tipo="pagamento_confirmado")
        .count()
        == 1
    )


@pytest.mark.django_db
def test_simulacao_nao_existe_fora_da_homologacao(compra_bh, settings):
    settings.AMBIENTE_HOMOLOGACAO = False
    unidade, dados = compra_bh
    cliente = APIClient()
    codigo = cliente.post("/api/pedidos/", dados, format="json").json()[
        "codigo_publico"
    ]
    resposta = cliente.post(f"/api/unidades/bh/pedidos/{codigo}/simular-pagamento/")
    assert resposta.status_code == 404
    assert Pagamento.objetos.por_unidade(unidade).get().estado == "pendente"


@pytest.mark.django_db
def test_simulacao_confere_unidade_e_codigo_sem_revelar_pedido(compra_bh, settings):
    settings.AMBIENTE_HOMOLOGACAO = True
    unidade, dados = compra_bh
    cliente = APIClient()
    codigo = cliente.post("/api/pedidos/", dados, format="json").json()[
        "codigo_publico"
    ]
    for url in [
        f"/api/unidades/sp/pedidos/{codigo}/simular-pagamento/",
        "/api/unidades/bh/pedidos/inexistente/simular-pagamento/",
    ]:
        assert cliente.post(url).status_code == 404
    assert Pagamento.objetos.por_unidade(unidade).get().estado == "pendente"


@pytest.mark.django_db(transaction=True)
def test_duas_requisicoes_simultaneas_recebem_o_mesmo_pedido(compra_bh):
    if connection.vendor != "postgresql":
        pytest.skip("Travas reais verificadas no PostgreSQL da CI.")
    unidade, dados = compra_bh

    def comprar():
        resposta = APIClient().post("/api/pedidos/", dados, format="json")
        assert resposta.status_code == 201
        return resposta.json()["codigo_publico"]

    codigos = executar_simultaneamente(comprar)
    assert codigos[0] == codigos[1]
    assert Pedido.objetos.por_unidade(unidade).count() == 1


@pytest.mark.django_db
def test_financeiro_so_contabiliza_apos_confirmacao_e_sem_duplicar(compra_bh, settings):
    if connection.vendor != "postgresql":
        pytest.skip("Agregações do financeiro verificadas no PostgreSQL da CI.")
    settings.AMBIENTE_HOMOLOGACAO = True
    unidade, dados = compra_bh
    cliente = APIClient()
    codigo = cliente.post("/api/pedidos/", dados, format="json").json()[
        "codigo_publico"
    ]
    dia = datetime(2026, 9, 25).date()

    def resumo():
        return consultar_financeiro(unidade=unidade, inicio=dia, fim=dia)

    assert resumo()["resumo"]["faturamento_confirmado"] == "0.00"
    url = f"/api/unidades/bh/pedidos/{codigo}/simular-pagamento/"
    assert cliente.post(url).status_code == 200
    assert cliente.post(url).status_code == 200
    financeiro = resumo()
    assert financeiro["dados_simulados"] is True
    assert financeiro["resumo"]["faturamento_confirmado"] == "20.00"
    assert financeiro["resumo"]["pedidos_validos"] == 1


@pytest.mark.django_db
def test_cobranca_expirada_nao_pode_ser_simulada(compra_bh, settings):
    settings.AMBIENTE_HOMOLOGACAO = True
    unidade, dados = compra_bh
    cliente = APIClient()
    codigo = cliente.post("/api/pedidos/", dados, format="json").json()[
        "codigo_publico"
    ]
    Pagamento.objetos.por_unidade(unidade).update(
        expira_em=datetime(2026, 9, 24, tzinfo=UTC)
    )
    resposta = cliente.post(f"/api/unidades/bh/pedidos/{codigo}/simular-pagamento/")
    assert resposta.status_code == 409
    assert Pagamento.objetos.por_unidade(unidade).get().aprovado_em is None
