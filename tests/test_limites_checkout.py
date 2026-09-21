import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from pedidos.serializadores_publicos import CheckoutSerializer


def dados_checkout():
    return {
        "slug_unidade": "bh",
        "tipo_entrega": "retirada",
        "cliente_nome": "Cliente de teste",
        "cliente_telefone": "31999990000",
        "itens": [{"produto_id": 1}],
    }


@pytest.mark.parametrize(
    "excesso", ["itens", "adicionais", "observacoes", "observacao_item"]
)
def test_checkout_recusa_volume_excessivo_antes_do_dominio(excesso):
    dados = dados_checkout()
    if excesso == "itens":
        dados["itens"] = [{"produto_id": 1}] * 201
    elif excesso == "adicionais":
        dados["itens"][0]["adicionais_ids"] = list(range(1, 102))
    elif excesso == "observacoes":
        dados["observacoes"] = "a" * 2001
    else:
        dados["itens"][0]["observacao"] = "a" * 2001

    entrada = CheckoutSerializer(data=dados)

    assert not entrada.is_valid()
    assert entrada.errors


def test_checkout_aceita_volume_no_limite_do_contrato():
    dados = dados_checkout()
    dados["observacoes"] = "a" * 2000
    dados["itens"] = [
        {
            "produto_id": 1,
            "observacao": "a" * 2000,
            "adicionais_ids": list(range(1, 101)),
        }
    ] * 200

    entrada = CheckoutSerializer(data=dados)

    assert entrada.is_valid(), entrada.errors


def test_api_recusa_lista_excessiva_sem_consultar_banco():
    cache.clear()
    dados = dados_checkout()
    dados["itens"] = [{"produto_id": 1}] * 201

    resposta = APIClient(enforce_csrf_checks=True).post(
        "/api/pedidos/", dados, format="json"
    )

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"
    cache.clear()
