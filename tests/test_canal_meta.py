import hashlib
import hmac
import json
import re
from unittest.mock import Mock

import pytest

from mensagens.canal import CanalWhatsappIndisponivel, obter_canal

pytest_plugins = ["tests.apoio_whatsapp"]


@pytest.fixture
def configuracao_meta(settings):
    settings.CANAL_WHATSAPP = "meta"
    settings.TOKEN_ACESSO_WHATSAPP = (
        "token-publico-exclusivo-do-teste"  # pragma: allowlist secret
    )
    settings.IDENTIFICADOR_NUMERO_WHATSAPP = "106540352242922"
    settings.VERSAO_API_WHATSAPP = "v26.0"
    return settings


@pytest.fixture
def conexao_meta(monkeypatch):
    resposta = Mock(status=200)
    resposta.read.return_value = json.dumps(
        {"messages": [{"id": "wamid.TESTE"}]}
    ).encode()
    conexao = Mock()
    conexao.getresponse.return_value = resposta
    fabrica = Mock(return_value=conexao)
    monkeypatch.setattr("http.client.HTTPSConnection", fabrica)
    return fabrica, conexao, resposta


def test_texto_e_enviado_ao_numero_configurado_na_cloud_api(
    configuracao_meta, conexao_meta
):
    fabrica, conexao, _ = conexao_meta

    identificador = obter_canal().enviar_texto(
        "+5531999990001", "Boa tarde.\nÉ a Belô."
    )

    assert identificador == "wamid.TESTE"
    fabrica.assert_called_once_with("graph.facebook.com", timeout=10)
    argumentos, opcoes = conexao.request.call_args
    assert argumentos[:2] == ("POST", "/v26.0/106540352242922/messages")
    assert json.loads(opcoes["body"]) == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "5531999990001",
        "type": "text",
        "text": {"body": "Boa tarde.\nÉ a Belô.", "preview_url": False},
    }
    assert opcoes["headers"]["Authorization"] == (
        "Bearer " + configuracao_meta.TOKEN_ACESSO_WHATSAPP
    )
    assert opcoes["headers"]["Content-Type"] == "application/json"
    conexao.close.assert_called_once()


def test_canal_meta_confere_a_assinatura_do_corpo_original(configuracao_meta):
    corpo = b'{"object":"whatsapp_business_account"}'
    assinatura = (
        "sha256="
        + hmac.new(
            configuracao_meta.SEGREDO_WEBHOOK_WHATSAPP.encode(), corpo, hashlib.sha256
        ).hexdigest()
    )
    canal = obter_canal()

    assert canal.verificar_assinatura(corpo, assinatura)
    assert not canal.verificar_assinatura(corpo + b" ", assinatura)


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("TOKEN_ACESSO_WHATSAPP", ""),
        ("IDENTIFICADOR_NUMERO_WHATSAPP", ""),
        ("IDENTIFICADOR_NUMERO_WHATSAPP", "123/456"),
        ("VERSAO_API_WHATSAPP", ""),
        ("VERSAO_API_WHATSAPP", "https://outro-servidor"),
        ("SEGREDO_WEBHOOK_WHATSAPP", ""),
    ],
)
def test_canal_meta_recusa_configuracao_incompleta(configuracao_meta, campo, valor):
    setattr(configuracao_meta, campo, valor)

    with pytest.raises(CanalWhatsappIndisponivel, match=campo):
        obter_canal()


@pytest.mark.parametrize("estado", [301, 400, 401, 429, 500])
def test_rejeicao_da_meta_nao_expoe_texto_nem_credenciais(
    configuracao_meta, conexao_meta, estado
):
    _, conexao, resposta = conexao_meta
    resposta.status = estado
    texto = "texto-privado-do-cliente"
    resposta.read.return_value = json.dumps(
        {
            "error": {
                "code": 190,
                "message": configuracao_meta.TOKEN_ACESSO_WHATSAPP + texto,
            }
        }
    ).encode()

    with pytest.raises(RuntimeError, match=f"HTTP {estado}.*190") as erro:
        obter_canal().enviar_texto("+5531999990001", texto)

    assert configuracao_meta.TOKEN_ACESSO_WHATSAPP not in str(erro.value)
    assert texto not in str(erro.value)
    conexao.close.assert_called_once()


def test_timeout_nao_e_registrado_como_envio_confirmado(
    configuracao_meta, conexao_meta
):
    _, conexao, _ = conexao_meta
    conexao.getresponse.side_effect = TimeoutError("detalhe-privado-da-conexao")

    with pytest.raises(RuntimeError, match="conexão com a Meta") as erro:
        obter_canal().enviar_texto("+5531999990001", "Boa tarde.")

    assert "detalhe-privado" not in str(erro.value)
    conexao.close.assert_called_once()


@pytest.mark.parametrize("corpo", [b"nao-json", b"{}", b'{"messages": []}'])
def test_resposta_sem_identificador_nao_confirma_envio(
    configuracao_meta, conexao_meta, corpo
):
    _, _, resposta = conexao_meta
    resposta.read.return_value = corpo

    with pytest.raises(RuntimeError, match="identificador"):
        obter_canal().enviar_texto("+5531999990001", "Boa tarde.")


@pytest.mark.django_db
def test_webhook_real_responde_ao_identificador_da_meta_sem_repetir(
    configuracao_meta, conexao_meta, bh_whatsapp, relogio
):
    from django.test import Client

    from mensagens.models import Contato

    bh_whatsapp.identificador_whatsapp = configuracao_meta.IDENTIFICADOR_NUMERO_WHATSAPP
    bh_whatsapp.save()
    valor = {
        "metadata": {"phone_number_id": bh_whatsapp.identificador_whatsapp},
        "messages": [
            {
                "id": "wamid.ENTRADA",
                "from": "553199990001",
                "timestamp": str(int(relogio.agora.timestamp())),
                "type": "text",
                "text": {"body": "oi"},
            }
        ],
    }
    corpo = json.dumps(
        {"entry": [{"changes": [{"field": "messages", "value": valor}]}]}
    ).encode()
    assinatura = (
        "sha256="
        + hmac.new(
            configuracao_meta.SEGREDO_WEBHOOK_WHATSAPP.encode(), corpo, hashlib.sha256
        ).hexdigest()
    )

    for _ in range(2):
        resposta = Client().post(
            "/api/webhooks/whatsapp/",
            corpo,
            content_type="application/json",
            HTTP_X_HUB_SIGNATURE_256=assinatura,
        )
        assert resposta.status_code == 200

    fabrica, conexao, _ = conexao_meta
    fabrica.assert_called_once()
    enviado = json.loads(conexao.request.call_args.kwargs["body"])
    assert enviado["to"] == "553199990001"
    assert enviado["text"]["body"].startswith("Boa tarde! Que bom ter você por aqui.")
    assert re.search(
        r"https://belo\.teste/bh#cliente=[A-Za-z0-9_-]{43}", enviado["text"]["body"]
    )
    assert (
        Contato.objetos.por_unidade(bh_whatsapp).get().numero_e164 == "+5531999990001"
    )
