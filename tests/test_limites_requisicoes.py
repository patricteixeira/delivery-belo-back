from unittest.mock import Mock

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from unidades.servicos import RecursoPublicoNaoEncontrado


@pytest.fixture(autouse=True)
def limpar_limites():
    cache.clear()
    yield
    cache.clear()


@pytest.mark.parametrize(
    ("caminho", "limite", "status_inicial"),
    [
        ("/api/autenticacao/entrar/", 5, 400),
        ("/api/pedidos/", 10, 400),
        ("/api/pedidos/token-inexistente/pagamentos/", 10, 404),
    ],
)
def test_cabecalho_forjado_nao_renova_limite_do_mesmo_cliente(
    caminho, limite, status_inicial, monkeypatch
):
    monkeypatch.setattr(
        "pedidos.visoes_publicas.regenerar_pix",
        Mock(side_effect=RecursoPublicoNaoEncontrado),
    )
    cliente = APIClient(enforce_csrf_checks=True)
    cliente.get("/api/autenticacao/csrf/")
    token_csrf = cliente.cookies["csrftoken"].value

    respostas = [
        cliente.post(
            caminho,
            {},
            format="json",
            REMOTE_ADDR="192.0.2.10",
            HTTP_X_FORWARDED_FOR=f"198.51.100.{indice + 1}",
            HTTP_X_CSRFTOKEN=token_csrf,
        )
        for indice in range(limite + 1)
    ]

    assert [resposta.status_code for resposta in respostas[:-1]] == [
        status_inicial
    ] * limite
    assert respostas[-1].status_code == 429
    assert respostas[-1].json()["erro"]["codigo"] == "LIMITE_EXCEDIDO"


def test_proxy_configurado_usa_ip_acrescentado_pelo_proxy(settings):
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}
    cliente = APIClient(enforce_csrf_checks=True)
    cliente.get("/api/autenticacao/csrf/")
    token_csrf = cliente.cookies["csrftoken"].value

    for indice in range(6):
        resposta = cliente.post(
            "/api/autenticacao/entrar/",
            {},
            format="json",
            REMOTE_ADDR="192.0.2.1",
            HTTP_X_FORWARDED_FOR=f"203.0.113.{indice}, 198.51.100.10",
            HTTP_X_CSRFTOKEN=token_csrf,
        )
        assert resposta.status_code == (400 if indice < 5 else 429)

    outro_cliente = cliente.post(
        "/api/autenticacao/entrar/",
        {},
        format="json",
        REMOTE_ADDR="192.0.2.1",
        HTTP_X_FORWARDED_FOR="198.51.100.11",
        HTTP_X_CSRFTOKEN=token_csrf,
    )
    assert outro_cliente.status_code == 400
