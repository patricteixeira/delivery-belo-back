import re
from urllib.parse import unquote

import pytest
from celery.exceptions import Retry
from rest_framework.test import APIClient

from mensagens import canal
from mensagens.models import MensagemEnviada, TipoMensagem
from mensagens.servicos import registrar_mensagem_recebida
from mensagens.tarefas import tarefa_enviar_mensagens_pagamento
from pedidos.models import Pedido
from tests.apoio_whatsapp import entrada
from tests.test_mensagens_pedido_whatsapp import _comprar, _pagar

pytestmark = pytest.mark.django_db
pytest_plugins = ["tests.apoio_whatsapp"]
URL_SIMULADOR = re.compile(
    r"^/administracao/bh/simulador-whatsapp#codigo=([A-Z0-9]{8})&pedido=BH-\d{3}$"
)


@pytest.fixture
def unidade(bh_whatsapp, settings):
    settings.AMBIENTE_HOMOLOGACAO = True
    return bh_whatsapp


def _comprar_aqui(unidade, aparelho: APIClient | None = None) -> Pedido:
    """Compra num aparelho e guarda o aparelho no pedido para pedir o código."""
    aparelho = aparelho or APIClient()
    pedido = _comprar(unidade, cliente=aparelho)
    pedido.aparelho = aparelho
    return pedido


def _gerar(pedido: Pedido, cliente: APIClient | None = None):
    return (cliente or pedido.aparelho).post(
        f"/api/unidades/bh/pedidos/{pedido.codigo_publico}/whatsapp/"
    )


def _codigo(pedido: Pedido) -> str:
    resposta = _gerar(pedido)
    assert resposta.status_code == 201, resposta.json()
    return URL_SIMULADOR.match(resposta.json()["url"]).group(1)


def _mandar_codigo(unidade, pedido, codigo, numero="+5531999990001"):
    registrar_mensagem_recebida(
        unidade=unidade,
        entrada=entrada(
            numero=numero,
            texto=f"Quero acompanhar o pedido {pedido.numero} · código {codigo}",
        ),
    )


def _tipos(unidade, numero=None) -> list[str]:
    mensagens = MensagemEnviada.objetos.por_unidade(unidade).order_by("id")
    if numero:
        mensagens = mensagens.filter(contato__numero_e164=numero)
    return [mensagem.tipo for mensagem in mensagens]


def test_botao_gera_link_para_o_simulador_com_canal_falso(unidade):
    pedido = _comprar_aqui(unidade)

    resposta = _gerar(pedido)

    assert resposta.status_code == 201
    assert "no-store" in resposta["Cache-Control"]
    assert URL_SIMULADOR.match(resposta.json()["url"])


def test_botao_exige_csrf(unidade):
    pedido = _comprar_aqui(unidade, APIClient(enforce_csrf_checks=True))

    assert _gerar(pedido).status_code == 403


def test_botao_exige_o_aparelho_da_compra(unidade):
    pedido = _comprar_aqui(unidade)

    resposta = _gerar(pedido, APIClient())

    assert resposta.status_code == 403
    assert resposta.json()["erro"]["codigo"] == "SEM_PERMISSAO"


def test_codigo_novo_revoga_o_anterior(unidade):
    pedido = _comprar_aqui(unidade)
    primeiro = _codigo(pedido)
    segundo = _codigo(pedido)

    _mandar_codigo(unidade, pedido, primeiro, numero="+5531988887777")
    _mandar_codigo(unidade, pedido, segundo)

    pedido.refresh_from_db()
    assert pedido.contato_whatsapp.numero_e164 == "+5531999990001"
    assert _tipos(unidade, "+5531988887777") == [TipoMensagem.CODIGO_INVALIDO]


def test_botao_gera_link_wa_me_com_canal_real(unidade, settings, monkeypatch):
    class CanalDeTeste(canal.CanalWhatsappFalso):
        pass

    monkeypatch.setitem(canal.CANAIS, "teste", CanalDeTeste)
    settings.CANAL_WHATSAPP = "teste"
    pedido = _comprar_aqui(unidade)

    url = _gerar(pedido).json()["url"]

    assert url.startswith("https://wa.me/5531990971329?text=")
    assert re.fullmatch(
        rf"Quero acompanhar o pedido {pedido.numero} · código [A-Z0-9]{{8}}",
        unquote(url.split("?text=")[1]),
    )


def test_codigo_valido_liga_pedido_pago_e_envia_comprovante(
    unidade, django_capture_on_commit_callbacks
):
    pedido = _comprar_aqui(unidade)
    _pagar(pedido, django_capture_on_commit_callbacks)
    codigo = _codigo(pedido)

    with django_capture_on_commit_callbacks(execute=True):
        _mandar_codigo(unidade, pedido, codigo)

    pedido.refresh_from_db()
    assert pedido.contato_whatsapp.numero_e164 == "+5531999990001"
    assert _tipos(unidade) == [
        TipoMensagem.PAGAMENTO_CONFIRMADO,
        TipoMensagem.RESUMO_PEDIDO,
    ]


def test_codigo_de_pedido_ainda_nao_pago_avisa_que_vai_avisar(
    unidade, django_capture_on_commit_callbacks
):
    pedido = _comprar_aqui(unidade)
    _mandar_codigo(unidade, pedido, _codigo(pedido))

    _pagar(pedido, django_capture_on_commit_callbacks)

    mensagens = list(MensagemEnviada.objetos.por_unidade(unidade).order_by("id"))
    assert [m.tipo for m in mensagens] == [
        TipoMensagem.VINCULO_PENDENTE,
        TipoMensagem.PAGAMENTO_CONFIRMADO,
        TipoMensagem.RESUMO_PEDIDO,
    ]
    assert mensagens[0].texto == (
        f"Pedido {pedido.numero} ligado a este número.\n"
        "Assim que o pagamento for confirmado, aviso por aqui.\n"
        "— equipe Belô BH."
    )


def test_codigo_vencido_responde_que_nao_vale(unidade, relogio):
    pedido = _comprar_aqui(unidade)
    codigo = _codigo(pedido)
    relogio.avancar(hours=24, minutes=1)

    _mandar_codigo(unidade, pedido, codigo)

    assert _tipos(unidade) == [TipoMensagem.CODIGO_INVALIDO]
    pedido.refresh_from_db()
    assert pedido.contato_whatsapp is None


def test_codigo_usado_por_outro_numero_nao_religa(unidade):
    pedido = _comprar_aqui(unidade)
    codigo = _codigo(pedido)
    _mandar_codigo(unidade, pedido, codigo, numero="+5531999990001")

    _mandar_codigo(unidade, pedido, codigo, numero="+5531988887777")

    pedido.refresh_from_db()
    assert pedido.contato_whatsapp.numero_e164 == "+5531999990001"
    assert _tipos(unidade, "+5531988887777") == [TipoMensagem.CODIGO_INVALIDO]


def test_acompanhamento_informa_whatsapp_vinculado(unidade):
    pedido = _comprar_aqui(unidade)
    rota = f"/api/unidades/bh/pedidos/{pedido.codigo_publico}/"
    assert APIClient().get(rota).json()["whatsapp_vinculado"] is False

    _mandar_codigo(unidade, pedido, _codigo(pedido))

    assert APIClient().get(rota).json()["whatsapp_vinculado"] is True


def test_pedido_ja_vinculado_nao_gera_codigo(unidade):
    pedido = _comprar_aqui(unidade)
    _mandar_codigo(unidade, pedido, _codigo(pedido))

    resposta = _gerar(pedido)

    assert resposta.status_code == 409


def test_rota_de_sp_responde_404(unidade):
    pedido = _comprar_aqui(unidade)

    resposta = APIClient().post(
        f"/api/unidades/sp/pedidos/{pedido.codigo_publico}/whatsapp/"
    )

    assert resposta.status_code == 404


class FalhaDoCanal(RuntimeError):
    pass


def test_falha_no_resumo_nao_desfaz_o_vinculo_nem_repete_o_comprovante(
    unidade, monkeypatch, django_capture_on_commit_callbacks
):
    pedido = _comprar_aqui(unidade)
    _pagar(pedido, django_capture_on_commit_callbacks)
    codigo = _codigo(pedido)
    enviados: list[str] = []
    falhas = {"resumo": 1}
    original = canal.CanalWhatsappFalso.enviar_texto

    def instavel(instancia, numero_e164, texto):
        if texto.startswith("*Seu pedido") and falhas["resumo"]:
            falhas["resumo"] -= 1
            raise FalhaDoCanal("canal fora do ar")
        enviados.append(texto)
        return original(instancia, numero_e164, texto)

    monkeypatch.setattr(canal.CanalWhatsappFalso, "enviar_texto", instavel)

    with django_capture_on_commit_callbacks() as pendentes:
        _mandar_codigo(unidade, pedido, codigo)
    [enviar_apos_commit] = pendentes
    with pytest.raises(Retry):  # o Celery agenda nova tentativa
        enviar_apos_commit()
    tarefa_enviar_mensagens_pagamento(pedido.id)  # nova tentativa do Celery

    pedido.refresh_from_db()
    assert pedido.contato_whatsapp.numero_e164 == "+5531999990001"
    assert [texto.split("\n")[0] for texto in enviados] == [
        "*Pagamento confirmado.*",
        f"*Seu pedido {pedido.numero}*",
    ]
