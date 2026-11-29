from datetime import UTC, datetime, timedelta

import pytest
from rest_framework.test import APIClient

from clientes.cookies import NOME_COOKIE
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
    assert caminho.startswith("/bh#cliente=")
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
        "enderecos": [],
        "tipo_entrega": "entrega",
    }


def test_link_do_bot_preenche_dados_da_ultima_compra_paga_do_numero(
    compra_bh, contato, settings
):
    settings.AMBIENTE_HOMOLOGACAO = True
    unidade, dados = compra_bh
    codigo_pedido = comprar(
        APIClient(), dados, tipo_entrega="entrega", endereco=ENDERECO
    ).json()["codigo_publico"]
    Pedido.objetos.por_unidade(unidade).filter(codigo_publico=codigo_pedido).update(
        lembrar_cliente=None
    )
    APIClient().post(f"/api/unidades/bh/pedidos/{codigo_pedido}/simular-pagamento/")
    cliente = APIClient()

    _entrar(cliente, _codigo(contato))

    perfil = cliente.get(URL).json()["cliente"]
    assert perfil == {
        "nome": "Pessoa Teste",
        "telefone": "+5531999990000",
        "endereco": ENDERECO,
        "enderecos": [{"id": perfil["enderecos"][0]["id"], "endereco": ENDERECO}],
        "tipo_entrega": "entrega",
    }


def test_novo_link_recupera_enderecos_do_contato_mesmo_com_telefone_de_entrega_editado(
    compra_bh, contato
):
    _, dados = compra_bh
    cliente = APIClient()
    assert _entrar(cliente, _codigo(contato)).status_code == 204
    extras = {
        "lembrar_cliente": True,
        "tipo_entrega": "entrega",
        "cliente_telefone": "31988887777",
    }
    assert comprar(cliente, dados, **extras, endereco=ENDERECO).status_code == 201
    outro_endereco = {**ENDERECO, "numero": "82"}
    assert comprar(cliente, dados, **extras, endereco=outro_endereco).status_code == 201

    outro_dispositivo = APIClient()
    assert _entrar(outro_dispositivo, _codigo(contato)).status_code == 204
    perfil = outro_dispositivo.get(URL).json()["cliente"]
    assert perfil == cliente.get(URL).json()["cliente"]
    assert perfil["nome"] == dados["cliente_nome"]
    assert perfil["telefone"] == "+5531988887777"
    assert [escolha["endereco"] for escolha in perfil["enderecos"]] == [
        outro_endereco,
        ENDERECO,
    ]
    assert APIClient().get(URL, {"telefone": contato.numero_e164}).json() == {
        "cliente": None
    }


def test_link_adota_enderecos_do_navegador_que_ja_comprou_com_o_mesmo_numero(
    compra_bh, contato
):
    _, dados = compra_bh
    cliente = APIClient()
    enderecos = [ENDERECO, {**ENDERECO, "numero": "82"}]
    for endereco in enderecos:
        assert (
            comprar(
                cliente,
                dados,
                lembrar_cliente=True,
                tipo_entrega="entrega",
                endereco=endereco,
            ).status_code
            == 201
        )
    perfil = cliente.get(URL).json()["cliente"]
    cookie_anterior = cliente.cookies[NOME_COOKIE].value
    assert _entrar(cliente, _codigo(contato)).status_code == 204
    assert cliente.get(URL).json()["cliente"] == perfil

    outro_dispositivo = APIClient()
    assert _entrar(outro_dispositivo, _codigo(contato)).status_code == 204
    assert outro_dispositivo.get(URL).json()["cliente"] == perfil
    acesso_anterior = APIClient()
    acesso_anterior.cookies[NOME_COOKIE] = cookie_anterior
    assert acesso_anterior.get(URL).json() == {"cliente": None}


def test_link_nao_adota_perfil_de_outro_telefone_no_mesmo_navegador(compra_bh, contato):
    _, dados = compra_bh
    cliente = APIClient()
    assert (
        comprar(
            cliente,
            dados,
            lembrar_cliente=True,
            tipo_entrega="entrega",
            cliente_telefone="31988887777",
            endereco=ENDERECO,
        ).status_code
        == 201
    )

    assert _entrar(cliente, _codigo(contato)).status_code == 204
    assert cliente.get(URL).json()["cliente"]["telefone"] == contato.numero_e164
    assert cliente.get(URL).json()["cliente"]["enderecos"] == []


def test_link_mantem_perfil_verificado_quando_navegador_tem_outros_dados(
    compra_bh, contato
):
    _, dados = compra_bh
    verificado = APIClient()
    assert _entrar(verificado, _codigo(contato)).status_code == 204
    assert (
        comprar(
            verificado,
            dados,
            lembrar_cliente=True,
            tipo_entrega="entrega",
            endereco=ENDERECO,
        ).status_code
        == 201
    )
    perfil = verificado.get(URL).json()["cliente"]
    cliente = APIClient()
    outro_endereco = {**ENDERECO, "numero": "82"}
    assert (
        comprar(
            cliente,
            dados,
            lembrar_cliente=True,
            tipo_entrega="entrega",
            endereco=outro_endereco,
        ).status_code
        == 201
    )

    assert _entrar(cliente, _codigo(contato)).status_code == 204
    assert cliente.get(URL).json()["cliente"] == perfil


def test_novo_link_nao_recupera_pedido_que_cliente_pediu_para_nao_lembrar(
    compra_bh, contato, settings
):
    settings.AMBIENTE_HOMOLOGACAO = True
    _, dados = compra_bh
    cliente = APIClient()
    assert _entrar(cliente, _codigo(contato)).status_code == 204
    resposta = comprar(
        cliente, dados, lembrar_cliente=False, tipo_entrega="entrega", endereco=ENDERECO
    )
    assert resposta.status_code == 201
    codigo = resposta.json()["codigo_publico"]
    assert (
        cliente.post(
            f"/api/unidades/bh/pedidos/{codigo}/simular-pagamento/"
        ).status_code
        == 200
    )

    assert cliente.get(URL).json() == {"cliente": None}
    assert _entrar(cliente, _codigo(contato)).status_code == 204
    assert cliente.get(URL).json()["cliente"] == {
        "nome": "",
        "telefone": contato.numero_e164,
        "endereco": {},
        "enderecos": [],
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
