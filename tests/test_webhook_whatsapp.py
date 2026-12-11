import hashlib
import hmac
import json
import re
from datetime import UTC, datetime

import pytest
from django.test import Client

from mensagens.canal import obter_texto_enviado_falso
from mensagens.meta import interpretar_webhook_meta
from mensagens.models import Contato, MensagemEnviada, TipoMensagem
from mensagens.tarefas import processar_webhook_whatsapp

pytest_plugins = ["tests.apoio_whatsapp"]
ROTA = "/api/webhooks/whatsapp/"
NUMERO_NEGOCIO = "106540352242922"


def _carga(field: str, valor: dict) -> dict:
    # Formato dos webhooks da Cloud API da Meta (objeto whatsapp_business_account).
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "102290129340398",
                "changes": [
                    {
                        "field": field,
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "553190971329",
                                "phone_number_id": NUMERO_NEGOCIO,
                            },
                            **valor,
                        },
                    }
                ],
            }
        ],
    }


def _mensagem(tipo="text", corpo="boa tarde", de="553199990001") -> dict:
    mensagem = {
        "from": de,
        "id": "wamid.HBgLNTUzMTk5OTkwMDAxFQIAEhgg",
        "timestamp": "1790866800",
        "type": tipo,
    }
    if tipo == "text":
        mensagem["text"] = {"body": corpo}
    else:
        mensagem[tipo] = {"id": "1234567890", "mime_type": "audio/ogg"}
    return _carga(
        "messages",
        {
            "contacts": [{"profile": {"name": "Cliente"}, "wa_id": de}],
            "messages": [mensagem],
        },
    )


def _eco() -> dict:
    return _carga(
        "smb_message_echoes",
        {
            "message_echoes": [
                {
                    "from": "553190971329",
                    "to": "553199990001",
                    "id": "wamid.ECO",
                    "timestamp": "1790866800",
                    "type": "text",
                    "text": {"body": "Oi, aqui é a Ju do Belô."},
                }
            ]
        },
    )


def _assinar(segredo: str, corpo: bytes) -> str:
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def _postar(carga: dict, segredo: str | None):
    corpo = json.dumps(carga).encode()
    cabecalhos = {}
    if segredo is not None:
        cabecalhos["HTTP_X_HUB_SIGNATURE_256"] = _assinar(segredo, corpo)
    return Client().post(ROTA, corpo, content_type="application/json", **cabecalhos)


def test_verificacao_devolve_desafio(client, settings):
    resposta = client.get(
        ROTA,
        {
            "hub.mode": "subscribe",
            "hub.verify_token": settings.TOKEN_VERIFICACAO_WHATSAPP,
            "hub.challenge": "1158201444",
        },
    )

    assert resposta.status_code == 200
    assert resposta.content == b"1158201444"
    assert resposta["Content-Type"].startswith("text/plain")


def test_verificacao_com_token_errado_e_recusada(client):
    resposta = client.get(
        ROTA,
        {"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "1"},
    )

    assert resposta.status_code == 403


@pytest.mark.django_db
def test_post_sem_assinatura_valida_e_recusado(settings, monkeypatch):
    enfileirados = []
    monkeypatch.setattr(processar_webhook_whatsapp, "delay", enfileirados.append)

    sem = _postar(_mensagem(), None)
    errada = _postar(_mensagem(), "outro-segredo")

    assert sem.status_code == errada.status_code == 401
    assert enfileirados == []
    assert not Contato.objetos.sem_escopo().exists()


@pytest.mark.django_db
def test_post_valido_responde_200_e_processa(settings, bh_whatsapp):
    bh_whatsapp.identificador_whatsapp = NUMERO_NEGOCIO
    bh_whatsapp.save()

    resposta = _postar(_mensagem(), settings.SEGREDO_WEBHOOK_WHATSAPP)

    assert resposta.status_code == 200
    [saudacao] = MensagemEnviada.objetos.por_unidade(bh_whatsapp)
    assert saudacao.tipo == TipoMensagem.SAUDACAO
    assert saudacao.contato.numero_e164 == "+5531999990001"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("tipo", "contatos", "chamamento"),
    [
        (
            "text",
            [
                {"wa_id": "553199990002", "profile": {"name": "Beatriz Costa"}},
                {"wa_id": "553199990001", "profile": {"name": "  Lívia Rocha  "}},
            ],
            ", Lívia",
        ),
        (
            "audio",
            [{"wa_id": "553199990001", "profile": {"name": "Ana-Clara Luz"}}],
            ", Ana-Clara",
        ),
        ("text", [], ""),
    ],
)
def test_cada_novo_pedido_recebe_a_saudacao_completa(
    settings, bh_whatsapp, relogio, tipo, contatos, chamamento
):
    bh_whatsapp.identificador_whatsapp = NUMERO_NEGOCIO
    bh_whatsapp.save(update_fields=["identificador_whatsapp"])
    carga = _mensagem(tipo=tipo, corpo="Fazer Pedido")
    valor = carga["entry"][0]["changes"][0]["value"]
    valor["contacts"] = contatos
    relogio.avancar(hours=-1)
    for numero, intervalo in enumerate(({}, {"hours": 3}, {"days": 14})):
        relogio.avancar(**intervalo)
        valor["messages"][0]["id"] = f"wamid.pedido.{numero}"
        valor["messages"][0]["timestamp"] = str(int(relogio.agora.timestamp()))
        resposta = _postar(carga, settings.SEGREDO_WEBHOOK_WHATSAPP)
        assert resposta.status_code == 200

    mensagens = list(MensagemEnviada.objetos.por_unidade(bh_whatsapp).order_by("id"))
    assert len(mensagens) == 3
    links = []
    saudacoes = ("Bom dia", "Boa tarde", "Boa tarde")
    for mensagem, saudacao in zip(mensagens, saudacoes, strict=True):
        texto = obter_texto_enviado_falso(mensagem.identificador_externo) or ""
        resultado = re.fullmatch(
            re.escape(
                f"{saudacao}{chamamento}! Que bom ter você por aqui.\n\n"
                "Nosso cardápio está aqui, pra você escolher com calma "
                "o que mais gostar:\n"
            )
            + r"(https://belo\.teste/bh#cliente=[A-Za-z0-9_-]{43})"
            + re.escape("\n\n— Equipe Belô BH."),
            texto,
        )
        assert resultado is not None
        links.append(resultado[1])

    assert len(set(links)) == 3


def test_mensagem_sem_texto_abre_conversa():
    [entrada] = interpretar_webhook_meta(_mensagem(tipo="audio"))

    assert entrada.texto == ""
    assert entrada.eco is False
    assert entrada.numero_cliente == "+5531999990001"
    assert entrada.recebida_em == datetime.fromtimestamp(1790866800, tz=UTC)
    assert entrada.identificador_numero_negocio == NUMERO_NEGOCIO


def test_eco_da_equipe_e_marcado():
    [entrada] = interpretar_webhook_meta(_eco())

    assert entrada.eco is True
    assert entrada.numero_cliente == "+5531999990001"
    assert entrada.texto == "Oi, aqui é a Ju do Belô."


def test_status_de_entrega_e_ignorado():
    carga = _carga(
        "messages",
        {"statuses": [{"id": "wamid.X", "status": "delivered", "timestamp": "1"}]},
    )

    assert interpretar_webhook_meta(carga) == []


@pytest.mark.django_db
def test_numero_de_negocio_desconhecido_e_ignorado(bh_whatsapp):
    processar_webhook_whatsapp(_mensagem())

    assert not Contato.objetos.por_unidade(bh_whatsapp).exists()


def test_recebimento_e_registrado_sem_conteudo_privado(settings, monkeypatch, caplog):
    monkeypatch.setattr(processar_webhook_whatsapp, "delay", lambda _carga: None)

    with caplog.at_level("INFO", logger="mensagens.visoes"):
        resposta = _postar(
            _mensagem(corpo="conteudo-privado"), settings.SEGREDO_WEBHOOK_WHATSAPP
        )

    assert resposta.status_code == 200
    assert "validado e enfileirado" in caplog.text
    assert "conteudo-privado" not in caplog.text
    assert settings.SEGREDO_WEBHOOK_WHATSAPP not in caplog.text


def test_fila_fora_do_ar_responde_503_para_a_meta_tentar_de_novo(settings, monkeypatch):
    from kombu.exceptions import OperationalError

    def indisponivel(_carga):
        raise OperationalError("fila indisponivel")

    monkeypatch.setattr(processar_webhook_whatsapp, "delay", indisponivel)

    resposta = _postar(_mensagem(), settings.SEGREDO_WEBHOOK_WHATSAPP)

    assert resposta.status_code == 503
    assert resposta.json()["erro"]["codigo"] == "FILA_INDISPONIVEL"


def test_rejeicao_de_entrega_da_meta_e_visivel_sem_dados_privados(caplog):
    carga = _carga(
        "messages",
        {
            "statuses": [
                {
                    "id": "wamid.TESTE",
                    "status": "failed",
                    "recipient_id": "553199990001",
                    "errors": [{"code": 131026, "title": "conteudo-privado"}],
                }
            ]
        },
    )

    processar_webhook_whatsapp(carga)

    assert "131026" in caplog.text
    assert "conteudo-privado" not in caplog.text
    assert "553199990001" not in caplog.text
