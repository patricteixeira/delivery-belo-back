import json

import pytest
from django.conf import settings
from django.test import Client

ROTA_CSRF = "/api/autenticacao/csrf/"
ROTA_ENTRAR = "/api/autenticacao/entrar/"
ORIGEM_FRONTEND_LOCAL = "http://localhost:3000"


@pytest.mark.django_db
def test_frontend_local_recebe_cors_com_credenciais_e_origem_csrf_confiavel() -> None:
    cliente = Client(enforce_csrf_checks=True)

    resposta_csrf = cliente.get(
        ROTA_CSRF,
        HTTP_ORIGIN=ORIGEM_FRONTEND_LOCAL,
    )

    assert resposta_csrf.status_code == 200
    assert resposta_csrf["Access-Control-Allow-Origin"] == ORIGEM_FRONTEND_LOCAL
    assert resposta_csrf["Access-Control-Allow-Credentials"] == "true"

    token_csrf = cliente.cookies[settings.CSRF_COOKIE_NAME].value
    resposta_login = cliente.post(
        ROTA_ENTRAR,
        data=json.dumps({"identificador": "inexistente", "senha": "senha-incorreta"}),
        content_type="application/json",
        HTTP_ORIGIN=ORIGEM_FRONTEND_LOCAL,
        HTTP_X_CSRFTOKEN=token_csrf,
        REMOTE_ADDR="198.51.100.80",
    )

    assert resposta_login.status_code == 401
    assert resposta_login.json()["erro"]["codigo"] == "CREDENCIAIS_INVALIDAS"


def test_preflight_local_autoriza_json_e_cabecalho_csrf() -> None:
    resposta = Client().options(
        ROTA_ENTRAR,
        HTTP_ORIGIN=ORIGEM_FRONTEND_LOCAL,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type,x-csrftoken",
    )

    assert resposta.status_code == 200
    assert resposta["Access-Control-Allow-Origin"] == ORIGEM_FRONTEND_LOCAL
    assert resposta["Access-Control-Allow-Credentials"] == "true"
    assert "x-csrftoken" in resposta["Access-Control-Allow-Headers"]


def test_origem_nao_permitida_nao_recebe_cabecalho_cors() -> None:
    resposta = Client().get(
        ROTA_CSRF,
        HTTP_ORIGIN="https://origem-nao-permitida.test",
    )

    assert "Access-Control-Allow-Origin" not in resposta
