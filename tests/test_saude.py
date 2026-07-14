import pytest
from django.db import OperationalError
from django.test import Client


@pytest.mark.django_db
def test_informa_que_aplicacao_e_banco_estao_saudaveis() -> None:
    resposta = Client().get("/api/saude/")

    assert resposta.status_code == 200
    assert resposta.json() == {
        "estado": "ok",
        "banco_dados": True,
    }


@pytest.mark.django_db
def test_informa_indisponibilidade_quando_banco_nao_responde(monkeypatch) -> None:
    def simular_banco_indisponivel():
        raise OperationalError("banco indisponível")

    monkeypatch.setattr("config.visoes.connection.cursor", simular_banco_indisponivel)

    resposta = Client().get("/api/saude/")

    assert resposta.status_code == 503
    assert resposta.json() == {
        "estado": "indisponivel",
        "banco_dados": False,
    }
