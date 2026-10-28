from datetime import UTC, datetime, timedelta

import pytest
from rest_framework.test import APIClient

from clientes.models import AcessoCliente
from clientes.servicos import emitir_link_bot
from mensagens.models import Contato
from pedidos.models import Pedido
from tests.test_cliente_lembrado import ENDERECO, URL, comprar, emitir_link

pytest_plugins = ["tests.test_checkout_homologacao"]
pytestmark = pytest.mark.django_db
AGORA = datetime(2026, 9, 25, 15, tzinfo=UTC)


@pytest.fixture
def contato(compra_bh):
    unidade, _ = compra_bh
    return Contato.objetos.por_unidade(unidade).create(
        unidade=unidade, numero_e164="+5531999990000", primeiro_contato_em=AGORA
    )


def _codigo(contato) -> str:
    caminho = emitir_link_bot(contato=contato)
    assert caminho.startswith("/bh/identificar#cliente=")
    return caminho.split("#cliente=")[1]


def _entrar(cliente: APIClient, codigo: str):
    cliente.get("/api/autenticacao/csrf/")
    return cliente.post(
        URL + "entrar/",
        {"codigo": codigo},
        format="json",
        HTTP_X_CSRFTOKEN=cliente.cookies["csrftoken"].value,
    )


def _avancar_relogio(monkeypatch, **intervalo) -> None:
    momento = AGORA + timedelta(**intervalo)
    monkeypatch.setattr("django.utils.timezone.now", lambda: momento)


def test_link_do_bot_preenche_so_o_telefone_na_primeira_compra(contato):
    cliente = APIClient()

    assert _entrar(cliente, _codigo(contato)).status_code == 204
    assert cliente.get(URL).json()["cliente"] == {
        "nome": "",
        "telefone": "+5531999990000",
        "endereco": {},
        "tipo_entrega": "entrega",
    }


def test_link_do_bot_preenche_dados_da_ultima_compra_paga_do_numero(
    compra_bh, contato, settings
):
    settings.AMBIENTE_HOMOLOGACAO = True
    _, dados = compra_bh
    codigo_pedido = comprar(
        APIClient(), dados, tipo_entrega="entrega", endereco=ENDERECO
    ).json()["codigo_publico"]
    APIClient().post(f"/api/unidades/bh/pedidos/{codigo_pedido}/simular-pagamento/")
    cliente = APIClient()

    _entrar(cliente, _codigo(contato))

    assert cliente.get(URL).json()["cliente"] == {
        "nome": "Pessoa Teste",
        "telefone": "+5531999990000",
        "endereco": ENDERECO,
        "tipo_entrega": "entrega",
    }


def test_link_do_bot_e_de_uso_unico(contato):
    codigo = _codigo(contato)

    assert _entrar(APIClient(), codigo).status_code == 204
    assert _entrar(APIClient(), codigo).status_code == 404


def test_link_do_bot_vale_24_horas(contato, monkeypatch):
    codigo = _codigo(contato)
    _avancar_relogio(monkeypatch, hours=24, minutes=1)

    assert _entrar(APIClient(), codigo).status_code == 404


def test_pedido_feito_pela_sessao_do_bot_fica_ligado_ao_contato(compra_bh, contato):
    _, dados = compra_bh
    cliente = APIClient()
    _entrar(cliente, _codigo(contato))

    resposta = comprar(cliente, dados, lembrar_cliente=True)

    pedido = Pedido.objetos.por_unidade(contato.unidade).get(
        codigo_publico=resposta.json()["codigo_publico"]
    )
    assert pedido.contato_whatsapp_id == contato.id


def test_pedido_ligado_ao_contato_mesmo_com_telefone_editado(compra_bh, contato):
    _, dados = compra_bh
    cliente = APIClient()
    _entrar(cliente, _codigo(contato))

    resposta = comprar(
        cliente, dados, lembrar_cliente=True, cliente_telefone="31988887777"
    )

    pedido = Pedido.objetos.por_unidade(contato.unidade).get(
        codigo_publico=resposta.json()["codigo_publico"]
    )
    assert pedido.cliente_telefone == "+5531988887777"
    assert pedido.contato_whatsapp_id == contato.id


@pytest.mark.parametrize("lembrar", [False, None])
def test_pedido_ligado_ao_contato_mesmo_sem_lembrar_dados(compra_bh, contato, lembrar):
    _, dados = compra_bh
    cliente = APIClient()
    _entrar(cliente, _codigo(contato))
    extras = {} if lembrar is None else {"lembrar_cliente": lembrar}

    resposta = comprar(cliente, dados, **extras)

    pedido = Pedido.objetos.por_unidade(contato.unidade).get(
        codigo_publico=resposta.json()["codigo_publico"]
    )
    assert pedido.contato_whatsapp_id == contato.id


def test_pedido_depois_de_24_horas_nao_fica_ligado(compra_bh, contato, monkeypatch):
    _, dados = compra_bh
    cliente = APIClient()
    _entrar(cliente, _codigo(contato))
    # Uma semana depois: o vínculo de 24 h passou e a casa do teste (só sexta) abre.
    _avancar_relogio(monkeypatch, days=7)

    resposta = comprar(cliente, dados, lembrar_cliente=True)

    pedido = Pedido.objetos.por_unidade(contato.unidade).get(
        codigo_publico=resposta.json()["codigo_publico"]
    )
    assert pedido.contato_whatsapp_id is None


def test_link_manual_da_equipe_continua_sem_contato(compra_bh, settings):
    codigo = emitir_link(compra_bh, settings)
    cliente = APIClient()

    assert _entrar(cliente, codigo).status_code == 204
    assert (
        AcessoCliente.objetos.por_unidade(compra_bh[0])
        .filter(contato__isnull=False)
        .count()
        == 0
    )
