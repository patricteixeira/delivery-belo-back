import hashlib
import hmac
from unittest.mock import Mock

import pytest
from django.conf import settings
from rest_framework.test import APIClient


def assinar(corpo):
    return hmac.new(
        settings.SEGREDO_WEBHOOK_PAGAMENTOS.encode(), corpo, hashlib.sha256
    ).hexdigest()


@pytest.mark.django_db
def test_webhook_valido_enfileira_so_identificador_sem_tocar_banco(
    monkeypatch, django_assert_num_queries
):
    enfileirar = Mock()
    monkeypatch.setattr(
        "pagamentos.tarefas.processar_evento_pagamento.delay", enfileirar
    )
    corpo = b'{"identificador_gateway":"falso-abc","estado":"aprovado"}'

    with django_assert_num_queries(0):
        resposta = APIClient(enforce_csrf_checks=True).post(
            "/api/webhooks/pagamentos/",
            corpo,
            content_type="application/json",
            HTTP_X_ASSINATURA=assinar(corpo),
        )

    assert resposta.status_code == 200
    enfileirar.assert_called_once_with("falso-abc")


@pytest.mark.django_db
@pytest.mark.parametrize("assinatura", ["", "invalida", "não-ascii"])
def test_assinatura_invalida_nao_enfileira(assinatura, monkeypatch):
    enfileirar = Mock()
    monkeypatch.setattr(
        "pagamentos.tarefas.processar_evento_pagamento.delay", enfileirar
    )

    resposta = APIClient().post(
        "/api/webhooks/pagamentos/",
        b'{"identificador_gateway":"falso-abc"}',
        content_type="application/json",
        HTTP_X_ASSINATURA=assinatura,
    )

    assert resposta.status_code == 401
    assert resposta.json()["erro"]["codigo"] == "ASSINATURA_INVALIDA"
    enfileirar.assert_not_called()


def test_segredo_publicado_anteriormente_nao_autentica_webhook(monkeypatch):
    enfileirar = Mock()
    monkeypatch.setattr(
        "pagamentos.tarefas.processar_evento_pagamento.delay", enfileirar
    )
    corpo = b'{"identificador_gateway":"falso-regressao-segredo-antigo"}'
    assinatura_antiga = hmac.new(
        b"segredo-local-de-desenvolvimento", corpo, hashlib.sha256
    ).hexdigest()

    resposta = APIClient().post(
        "/api/webhooks/pagamentos/",
        corpo,
        content_type="application/json",
        HTTP_X_ASSINATURA=assinatura_antiga,
    )

    assert resposta.status_code == 401
    enfileirar.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize("corpo", [b"{", b"{}", b'{"identificador_gateway":true}'])
def test_evento_malformado_nao_e_enfileirado(corpo, monkeypatch):
    enfileirar = Mock()
    monkeypatch.setattr(
        "pagamentos.tarefas.processar_evento_pagamento.delay", enfileirar
    )
    resposta = APIClient().post(
        "/api/webhooks/pagamentos/",
        corpo,
        content_type="application/json",
        HTTP_X_ASSINATURA=assinar(corpo),
    )
    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"
    enfileirar.assert_not_called()


@pytest.mark.django_db
def test_falha_ao_enfileirar_devolve_503_para_provedor_reenviar(monkeypatch):
    enfileirar = Mock(side_effect=ConnectionError("Redis indisponível"))
    monkeypatch.setattr(
        "pagamentos.tarefas.processar_evento_pagamento.delay", enfileirar
    )
    corpo = b'{"identificador_gateway":"falso-abc"}'
    resposta = APIClient().post(
        "/api/webhooks/pagamentos/",
        corpo,
        content_type="application/json",
        HTTP_X_ASSINATURA=assinar(corpo),
    )
    assert resposta.status_code == 503
