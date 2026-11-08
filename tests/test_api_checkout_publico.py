from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from cardapio.models import Categoria, Produto
from pagamentos.gateway import GatewayPixFalso, GatewayPixIndisponivel
from pagamentos.models import CobrancaFalsa, EstadoPagamento, Pagamento
from pagamentos.servicos import expirar_pagamento
from pedidos.models import EstadoPedido, Pedido
from unidades.models import Unidade


@pytest.fixture(autouse=True)
def ambiente_checkout(monkeypatch):
    cache.clear()
    monkeypatch.setattr(
        "unidades.servicos.timezone.now", lambda: datetime(2026, 9, 4, 15, tzinfo=UTC)
    )
    yield
    cache.clear()


@pytest.fixture
def carrinho():
    unidade = Unidade.objects.create(
        nome="Casa BH",
        slug="bh-checkout",
        horarios_funcionamento=[{"dia_semana": 4, "abre": "08:00", "fecha": "18:00"}],
    )
    categoria = Categoria.objetos.por_unidade(unidade).create(
        unidade=unidade, nome="Cafés"
    )
    produto = Produto.objetos.por_unidade(unidade).create(
        unidade=unidade, categoria=categoria, nome="Espresso", preco=Decimal("10.00")
    )
    return unidade, {
        "slug_unidade": unidade.slug,
        "tipo_entrega": "retirada",
        "cliente_nome": "Maria Silva",
        "cliente_telefone": "31999990000",
        "observacoes": "Dado privado",
        "itens": [{"produto_id": produto.id, "quantidade": 2}],
    }


def criar_checkout(dados):
    return APIClient(enforce_csrf_checks=True).post(
        "/api/pedidos/", dados, format="json"
    )


ENDERECO_ENTREGA = {
    "cep": "30110-000",
    "logradouro": "Rua da Bahia",
    "numero": "100",
    "bairro": "Centro",
    "cidade": "Belo Horizonte",
    "complemento": "",
}


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("extra", "x" * 4096),
        ("cep", "BH30110000"),
        ("logradouro", "x" * 201),
        ("numero", "x" * 31),
        ("complemento", "x" * 201),
        ("bairro", "x" * 101),
        ("cidade", "x" * 101),
        ("bairro", {"valor": "Centro"}),
        ("cidade", ["Belo Horizonte"]),
        ("numero", 123),
        ("bairro", "Centro\x00"),
        ("complemento", "Piso\n2"),
    ],
)
def test_checkout_recusa_endereco_fora_do_contrato(carrinho, campo, valor):
    unidade, dados = carrinho
    dados.update(tipo_entrega="entrega", endereco={**ENDERECO_ENTREGA, campo: valor})

    resposta = criar_checkout(dados)

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"
    assert not Pedido.objetos.por_unidade(unidade).exists()
    assert not CobrancaFalsa.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("cep", ["30110-000", "30110000"])
def test_checkout_aceita_campos_nos_limites_e_normaliza_espacos(carrinho, cep):
    unidade, dados = carrinho
    endereco = {
        "cep": cep,
        "logradouro": "Á" * 200,
        "numero": "1" * 30,
        "bairro": "B" * 100,
        "cidade": "C" * 100,
        "complemento": "D" * 200,
    }
    dados.update(tipo_entrega="entrega", endereco={**endereco, "cep": f" {cep} "})

    resposta = criar_checkout(dados)

    assert resposta.status_code == 201
    assert Pedido.objetos.por_unidade(unidade).get().endereco == endereco


@pytest.mark.django_db
def test_checkout_recalcula_dinheiro_e_cria_pedido_com_cobranca(carrinho):
    unidade, dados = carrinho
    dados.update(total="0.01", taxa_entrega="0.00", desconto="999.00")
    dados["itens"][0]["preco"] = "0.01"

    resposta = criar_checkout(dados)

    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["total"] == "20.00"
    assert corpo["pagamento"]["valor"] == "20.00"
    assert corpo["pagamento"]["copia_e_cola"]
    assert corpo["pagamento"]["expira_em"]
    pedido = Pedido.objetos.por_unidade(unidade).get()
    assert pedido.estado == EstadoPedido.CRIADO
    assert pedido.itens.get().preco_unitario_snapshot == Decimal("10.00")


@pytest.mark.django_db
def test_acompanhamento_por_token_nao_expoe_dados_pessoais(carrinho):
    unidade, dados = carrinho
    criacao = criar_checkout(dados)
    assert criacao.status_code == 201
    codigo = criacao.json()["codigo_publico"]

    resposta = APIClient().get(f"/api/pedidos/{codigo}/")

    assert resposta.status_code == 200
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
    assert "no-store" in resposta["Cache-Control"]
    assert "Maria" not in resposta.content.decode()
    assert "31999990000" not in resposta.content.decode()
    pedido = Pedido.objetos.por_unidade(unidade).get()
    assert APIClient().get(f"/api/pedidos/{pedido.id}/").status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize(
    "defeito", ["vazio", "quantidade", "produto", "telefone", "endereco"]
)
def test_checkout_invalido_nao_cria_pedido_ou_cobranca(carrinho, defeito):
    unidade, dados = carrinho
    if defeito == "vazio":
        dados["itens"] = []
    elif defeito == "quantidade":
        dados["itens"][0]["quantidade"] = 0
    elif defeito == "produto":
        dados["itens"][0]["produto_id"] = 999999
    elif defeito == "telefone":
        dados["cliente_telefone"] = "123"
    else:
        dados["tipo_entrega"] = "entrega"

    resposta = criar_checkout(dados)

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"
    assert not Pedido.objetos.por_unidade(unidade).exists()
    assert not CobrancaFalsa.objects.exists()


@pytest.mark.django_db
def test_checkout_revalida_expediente_no_servidor(carrinho):
    unidade, dados = carrinho
    unidade.horarios_funcionamento = []
    unidade.save(update_fields=["horarios_funcionamento"])

    resposta = criar_checkout(dados)

    assert resposta.status_code == 400
    assert not Pedido.objetos.por_unidade(unidade).exists()


@pytest.mark.django_db
def test_checkout_nao_aceita_produto_de_outra_unidade(carrinho):
    unidade, dados = carrinho
    outra = Unidade.objects.create(
        nome="SP", slug="sp", horarios_funcionamento=unidade.horarios_funcionamento
    )
    dados["slug_unidade"] = outra.slug

    assert criar_checkout(dados).status_code == 400
    assert not Pedido.objetos.sem_escopo().exists()


@pytest.mark.django_db
def test_falha_do_gateway_desfaz_pedido_itens_e_eventos(carrinho, monkeypatch):
    unidade, dados = carrinho
    gateway = Mock()
    gateway.criar_cobranca.side_effect = GatewayPixIndisponivel("Indisponível")
    monkeypatch.setattr("pagamentos.servicos.obter_gateway", lambda: gateway)

    resposta = criar_checkout(dados)

    assert resposta.status_code == 503
    assert resposta.json()["erro"]["codigo"] == "PAGAMENTO_INDISPONIVEL"
    assert not Pedido.objetos.por_unidade(unidade).exists()
    assert not Pagamento.objetos.por_unidade(unidade).exists()


@pytest.mark.django_db
def test_regeneracao_preserva_tentativa_expirada(carrinho):
    unidade, dados = carrinho
    criacao = criar_checkout(dados)
    assert criacao.status_code == 201
    codigo = criacao.json()["codigo_publico"]
    primeiro = Pagamento.objetos.por_unidade(unidade).get()
    GatewayPixFalso().expirar(primeiro.identificador_gateway)
    expirar_pagamento(primeiro.id)

    resposta = APIClient().post(f"/api/pedidos/{codigo}/pagamentos/", {}, format="json")

    assert resposta.status_code == 201
    assert Pagamento.objetos.por_unidade(unidade).count() == 2
    primeiro.refresh_from_db()
    assert primeiro.estado == EstadoPagamento.EXPIRADO
    assert resposta.json()["pagamento"]["copia_e_cola"] != primeiro.codigo_copia_e_cola


@pytest.mark.django_db
def test_regeneracao_recusa_cobranca_viva(carrinho):
    unidade, dados = carrinho
    criacao = criar_checkout(dados)
    assert criacao.status_code == 201
    codigo = criacao.json()["codigo_publico"]

    resposta = APIClient().post(f"/api/pedidos/{codigo}/pagamentos/", {}, format="json")

    assert resposta.status_code == 409
    assert Pagamento.objetos.por_unidade(unidade).count() == 1


@pytest.mark.django_db
def test_checkout_limita_dez_tentativas_por_ip(carrinho):
    _, dados = carrinho
    dados["itens"] = []
    for _ in range(10):
        assert criar_checkout(dados).status_code == 400
    assert criar_checkout(dados).status_code == 429


@pytest.mark.django_db
def test_codigo_publico_inexistente_devolve_404():
    resposta = APIClient().get("/api/pedidos/nao-existe/")
    assert resposta.status_code == 404
    assert resposta.json()["erro"]["codigo"] == "NAO_ENCONTRADO"


@pytest.mark.django_db
def test_total_fora_da_precisao_monetaria_e_recusado_sem_erro_interno(carrinho):
    unidade, dados = carrinho
    Produto.objetos.por_unidade(unidade).update(preco=Decimal("999999.99"))

    resposta = criar_checkout(dados)

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"
    assert not Pedido.objetos.por_unidade(unidade).exists()


@pytest.mark.django_db
def test_checkout_respeita_limite_de_tamanho_do_corpo(carrinho, settings):
    unidade, dados = carrinho
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 1000
    dados["preenchimento_teste"] = "x" * 2000

    resposta = criar_checkout(dados)

    assert resposta.status_code == 400
    assert not Pedido.objetos.por_unidade(unidade).exists()
