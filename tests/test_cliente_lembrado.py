from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

import pytest
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from contas.models import Usuario
from pedidos.models import Pedido
from tests.test_concorrencia_pagamentos import executar_simultaneamente
from unidades.models import PapelUsuarioUnidade, VinculoUsuarioUnidade

pytest_plugins = ["tests.test_checkout_homologacao"]
pytestmark = pytest.mark.django_db
URL = "/api/unidades/bh/cliente/"
ENDERECO = {
    "cep": "30130-174",
    "logradouro": "Rua Sergipe",
    "numero": "1329",
    "bairro": "Savassi",
    "cidade": "Belo Horizonte",
    "complemento": "Portaria",
}


def comprar(cliente, dados, **alteracoes):
    entrada = {**deepcopy(dados), "chave_checkout": str(uuid4()), **alteracoes}
    cliente.get("/api/autenticacao/csrf/")
    return cliente.post(
        "/api/pedidos/",
        entrada,
        format="json",
        HTTP_X_CSRFTOKEN=cliente.cookies["csrftoken"].value,
    )


def test_lembra_nome_telefone_e_endereco_sem_expor_dados_no_cookie(compra_bh, settings):
    settings.SESSION_COOKIE_SECURE = True
    _, dados = compra_bh
    cliente = APIClient()
    resposta = comprar(
        cliente, dados, lembrar_cliente=True, tipo_entrega="entrega", endereco=ENDERECO
    )
    assert resposta.status_code == 201
    cookie = resposta.cookies["belo_cliente_bh"]
    assert cookie["httponly"]
    assert cookie["secure"]
    assert cookie["samesite"] == "Lax"
    assert cookie["max-age"] == 180 * 24 * 60 * 60
    assert "31999990000" not in cookie.value
    assert "Sergipe" not in cookie.value
    lembrado = cliente.get(URL)
    assert lembrado.status_code == 200
    assert "no-store" in lembrado["Cache-Control"]
    assert lembrado.json()["cliente"] == {
        "nome": "Pessoa Teste",
        "telefone": "+5531999990000",
        "endereco": ENDERECO,
        "tipo_entrega": "entrega",
    }


def test_telefone_digitado_nao_autoriza_consulta_em_outro_navegador(compra_bh):
    _, dados = compra_bh
    comprar(
        APIClient(),
        dados,
        lembrar_cliente=True,
        tipo_entrega="entrega",
        endereco=ENDERECO,
    )
    outro = APIClient()
    assert outro.get(URL, {"telefone": dados["cliente_telefone"]}).json() == {
        "cliente": None
    }
    assert outro.get("/api/unidades/sp/cliente/").status_code == 404


def test_retirada_preserva_endereco_anterior_e_edicao_nao_muda_pedido_antigo(compra_bh):
    unidade, dados = compra_bh
    cliente = APIClient()
    primeiro = comprar(
        cliente, dados, lembrar_cliente=True, tipo_entrega="entrega", endereco=ENDERECO
    ).json()
    assert (
        comprar(
            cliente, dados, lembrar_cliente=True, cliente_nome="Nome atualizado"
        ).status_code
        == 201
    )
    salvo = cliente.get(URL).json()["cliente"]
    assert salvo["endereco"] == ENDERECO
    assert salvo["nome"] == "Nome atualizado"
    assert (
        Pedido.objetos.por_unidade(unidade)
        .get(codigo_publico=primeiro["codigo_publico"])
        .cliente_nome
        == "Pessoa Teste"
    )


def test_outro_telefone_nao_herda_endereco_e_opt_out_esquece_dispositivo(compra_bh):
    _, dados = compra_bh
    cliente = APIClient()
    comprar(
        cliente, dados, lembrar_cliente=True, tipo_entrega="entrega", endereco=ENDERECO
    )
    comprar(cliente, dados, lembrar_cliente=True, cliente_telefone="31988880000")
    assert cliente.get(URL).json()["cliente"]["endereco"] == {}
    comprar(cliente, dados, lembrar_cliente=False)
    assert cliente.get(URL).json() == {"cliente": None}


def test_esquecer_revoga_cookie_copiado_e_exige_csrf(compra_bh):
    _, dados = compra_bh
    cliente = APIClient(enforce_csrf_checks=True)
    assert comprar(cliente, dados, lembrar_cliente=True).status_code == 201
    outro = APIClient()
    outro.cookies["belo_cliente_bh"] = cliente.cookies["belo_cliente_bh"].value
    assert cliente.delete(URL).status_code == 403
    assert (
        cliente.delete(
            URL, HTTP_X_CSRFTOKEN=cliente.cookies["csrftoken"].value
        ).status_code
        == 204
    )
    assert outro.get(URL).json() == {"cliente": None}


def test_checkout_que_lembra_exige_csrf_e_falha_nao_troca_dados(compra_bh):
    _, dados = compra_bh
    cliente = APIClient(enforce_csrf_checks=True)
    assert (
        cliente.post(
            "/api/pedidos/", {**dados, "lembrar_cliente": True}, format="json"
        ).status_code
        == 403
    )
    comprar(cliente, dados, lembrar_cliente=True)
    resposta = comprar(
        cliente,
        dados,
        lembrar_cliente=True,
        cliente_nome="Outro",
        total_conferido="1.00",
    )
    assert resposta.status_code == 400
    assert cliente.get(URL).json()["cliente"]["nome"] == "Pessoa Teste"


def emitir_link(compra_bh, settings):
    settings.AMBIENTE_HOMOLOGACAO = True
    unidade, dados = compra_bh
    navegador = APIClient()
    codigo = comprar(
        navegador, dados, tipo_entrega="entrega", endereco=ENDERECO
    ).json()["codigo_publico"]
    navegador.post(f"/api/unidades/bh/pedidos/{codigo}/simular-pagamento/")
    pedido = Pedido.objetos.por_unidade(unidade).get(codigo_publico=codigo)
    equipe = APIClient()
    usuario = Usuario.objects.create_user(username="equipe")
    VinculoUsuarioUnidade.objects.create(
        usuario=usuario, unidade=unidade, papel=PapelUsuarioUnidade.GERENTE_UNIDADE
    )
    equipe.force_authenticate(usuario)
    url = f"/api/administracao/unidades/bh/pedidos/{pedido.id}/link-cliente/"
    assert APIClient().post(url).status_code in {401, 403}
    resposta = equipe.post(url)
    assert resposta.status_code == 201
    assert "no-store" in resposta["Cache-Control"]
    return resposta.json()["caminho"].split("#cliente=")[1]


def test_link_pessoal_reconhece_em_outro_aparelho_uma_unica_vez(compra_bh, settings):
    codigo = emitir_link(compra_bh, settings)
    cliente = APIClient(enforce_csrf_checks=True)
    url = URL + "entrar/"
    assert cliente.post(url, {"codigo": codigo}, format="json").status_code == 403
    cliente.get("/api/autenticacao/csrf/")
    csrf = cliente.cookies["csrftoken"].value
    assert (
        cliente.post(
            url, {"codigo": codigo}, format="json", HTTP_X_CSRFTOKEN=csrf
        ).status_code
        == 204
    )
    assert cliente.get(URL).json()["cliente"]["endereco"] == ENDERECO
    assert (
        cliente.post(
            url, {"codigo": codigo}, format="json", HTTP_X_CSRFTOKEN=csrf
        ).status_code
        == 404
    )
    assert APIClient().get(URL).json() == {"cliente": None}


def test_acessos_expirados_nao_revelam_dados(compra_bh, settings):
    codigo = emitir_link(compra_bh, settings)
    from clientes.models import AcessoCliente

    unidade, dados = compra_bh
    cliente = APIClient()
    comprar(cliente, dados, lembrar_cliente=True)
    AcessoCliente.objetos.por_unidade(unidade).update(
        expira_em=timezone.now() - timedelta(seconds=1)
    )
    assert cliente.get(URL).json() == {"cliente": None}
    assert (
        cliente.post(URL + "entrar/", {"codigo": codigo}, format="json").status_code
        == 404
    )


def test_resposta_perdida_na_retirada_nao_apaga_endereco_lembrado(compra_bh):
    _, dados = compra_bh
    cliente = APIClient()
    comprar(
        cliente, dados, lembrar_cliente=True, tipo_entrega="entrega", endereco=ENDERECO
    )
    cookie_anterior = cliente.cookies["belo_cliente_bh"].value
    chave = str(uuid4())
    assert (
        comprar(cliente, dados, lembrar_cliente=True, chave_checkout=chave).status_code
        == 201
    )
    cliente.cookies["belo_cliente_bh"] = cookie_anterior
    assert (
        comprar(cliente, dados, lembrar_cliente=True, chave_checkout=chave).status_code
        == 201
    )
    assert cliente.get(URL).json()["cliente"]["endereco"] == ENDERECO


@pytest.mark.django_db(transaction=True)
def test_link_usado_simultaneamente_autoriza_apenas_um_aparelho(compra_bh, settings):
    if connection.vendor != "postgresql":
        pytest.skip("Bloqueio de linha validado no PostgreSQL do CI.")
    codigo = emitir_link(compra_bh, settings)
    respostas = executar_simultaneamente(
        lambda: (
            APIClient()
            .post(URL + "entrar/", {"codigo": codigo}, format="json")
            .status_code
        )
    )
    assert sorted(respostas) == [204, 404]
