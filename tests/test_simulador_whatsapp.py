import re

import pytest

from auditoria.models import EventoAuditoria
from mensagens import canal
from mensagens.models import Contato
from tests.test_api_cardapio_administrativo import (
    _cliente_autenticado,
    _criar_operador,
    _obter_token_csrf,
    _requisicao_json,
)
from unidades.models import PapelUsuarioUnidade

pytestmark = pytest.mark.django_db
pytest_plugins = ["tests.apoio_whatsapp"]
ROTA = "/api/administracao/unidades/bh/whatsapp-simulado/mensagens/"


def _conversar(unidade, papel, numero="+5531999990001", texto="boa tarde"):
    cliente = _cliente_autenticado(_criar_operador(unidade, papel))
    token = _obter_token_csrf(cliente)
    resposta = _requisicao_json(
        cliente, "post", ROTA, {"numero": numero, "texto": texto}, token
    )
    return cliente, resposta


def test_gestao_conversa_com_o_bot_pelo_simulador(bh_whatsapp):
    _, resposta = _conversar(bh_whatsapp, PapelUsuarioUnidade.GERENTE_UNIDADE)

    assert resposta.status_code == 201
    cliente, bot = resposta.json()["mensagens"]
    assert cliente == {
        "direcao": "cliente",
        "texto": "boa tarde",
        "momento": cliente["momento"],
        "estado": None,
    }
    assert bot["direcao"] == "bot"
    assert bot["estado"] == "enviada"
    # O simulador mostra o link real, guardado só no cache do canal falso.
    assert bot["texto"].startswith("Boa tarde! Que bom ter você por aqui.")
    assert re.search(r"https://belo\.teste/bh#cliente=[A-Za-z0-9_-]{43}", bot["texto"])


def test_atendente_nao_usa_o_simulador(bh_whatsapp):
    _, resposta = _conversar(bh_whatsapp, PapelUsuarioUnidade.ATENDENTE)

    assert resposta.status_code == 403


def test_simulador_some_com_canal_real(bh_whatsapp, settings, monkeypatch):
    monkeypatch.setitem(canal.CANAIS, "teste", canal.CanalWhatsappFalso)
    settings.CANAL_WHATSAPP = "teste"

    _, resposta = _conversar(bh_whatsapp, PapelUsuarioUnidade.GERENTE_UNIDADE)

    assert resposta.status_code == 404


def test_simulador_nao_entra_na_auditoria(bh_whatsapp):
    _conversar(bh_whatsapp, PapelUsuarioUnidade.ADMIN_GERAL)

    assert not EventoAuditoria.objetos.por_unidade(bh_whatsapp).exists()


def test_numero_do_simulador_e_normalizado_e_a_conversa_e_consultada(bh_whatsapp):
    cliente, _ = _conversar(
        bh_whatsapp, PapelUsuarioUnidade.GERENTE_UNIDADE, numero="31 99999-0001"
    )

    consulta = cliente.get(ROTA, {"numero": "+5531999990001"})
    outro = cliente.get(ROTA, {"numero": "+5531988887777"})

    assert Contato.objetos.por_unidade(bh_whatsapp).get().numero_e164 == (
        "+5531999990001"
    )
    assert [m["direcao"] for m in consulta.json()["mensagens"]] == ["cliente", "bot"]
    assert outro.json()["mensagens"] == []
