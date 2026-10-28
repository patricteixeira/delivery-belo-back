import hashlib
import hmac

import pytest
from django.db import IntegrityError

from mensagens.canal import (
    CanalWhatsappFalso,
    CanalWhatsappIndisponivel,
    obter_canal,
    obter_texto_enviado_falso,
)
from mensagens.models import Contato

pytest_plugins = ["tests.apoio_whatsapp"]


def _assinar(segredo: str, corpo: bytes) -> str:
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def test_canal_falso_recusado_sem_permissao(settings):
    settings.CANAL_WHATSAPP = "falso"
    settings.PERMITIR_CANAL_WHATSAPP_FALSO = False

    with pytest.raises(CanalWhatsappIndisponivel, match="falso"):
        obter_canal()


def test_canal_desconhecido_recusado(settings):
    settings.CANAL_WHATSAPP = "inexistente"

    with pytest.raises(CanalWhatsappIndisponivel, match="inexistente"):
        obter_canal()


def test_canal_vazio_significa_bot_desligado(settings):
    settings.CANAL_WHATSAPP = ""

    with pytest.raises(CanalWhatsappIndisponivel, match="desligado"):
        obter_canal()


def test_assinatura_valida_e_invalida(settings):
    corpo = b'{"object": "whatsapp_business_account"}'
    canal = obter_canal()

    assert canal.verificar_assinatura(
        corpo, _assinar(settings.SEGREDO_WEBHOOK_WHATSAPP, corpo)
    )
    assert not canal.verificar_assinatura(corpo, _assinar("outro-segredo", corpo))
    assert not canal.verificar_assinatura(corpo, "")


def test_sem_segredo_nenhuma_assinatura_vale(settings):
    corpo = b"{}"
    settings.SEGREDO_WEBHOOK_WHATSAPP = ""

    assert not obter_canal().verificar_assinatura(corpo, _assinar("", corpo))


def test_canal_falso_nao_usa_rede_e_devolve_identificador(monkeypatch):
    def proibido(*_args, **_kwargs):
        raise AssertionError("o canal falso não pode abrir conexões")

    monkeypatch.setattr("socket.create_connection", proibido)
    canal = obter_canal()

    assert isinstance(canal, CanalWhatsappFalso)
    assert canal.enviar_texto("+5531999990001", "Boa tarde.").startswith("falso-")


@pytest.mark.django_db
def test_contato_e_unico_por_unidade_e_numero(bh_whatsapp, relogio):
    Contato.objetos.por_unidade(bh_whatsapp).create(
        unidade=bh_whatsapp,
        numero_e164="+5531999990001",
        primeiro_contato_em=relogio.agora,
    )

    with pytest.raises(IntegrityError):
        Contato.objetos.por_unidade(bh_whatsapp).create(
            unidade=bh_whatsapp,
            numero_e164="+5531999990001",
            primeiro_contato_em=relogio.agora,
        )


def test_canal_falso_guarda_o_texto_real_por_um_dia(relogio):
    canal = obter_canal()

    identificador = canal.enviar_texto("+5531999990001", "link #cliente=segredo")

    assert obter_texto_enviado_falso(identificador) == "link #cliente=segredo"
    assert obter_texto_enviado_falso("falso-inexistente") is None
