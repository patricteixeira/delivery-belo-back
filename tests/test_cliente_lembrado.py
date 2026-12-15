from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

import pytest
from django.core.cache import cache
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
    perfil = lembrado.json()["cliente"]
    assert perfil == {
        "nome": "Pessoa Teste",
        "telefone": "+5531999990000",
        "endereco": ENDERECO,
        "enderecos": [{"id": perfil["enderecos"][0]["id"], "endereco": ENDERECO}],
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


def test_historico_mostra_so_pedidos_pagos_do_perfil_lembrado(compra_bh, settings):
    settings.AMBIENTE_HOMOLOGACAO = True
    _, dados = compra_bh
    cliente = APIClient()
    outro_navegador = APIClient()

    def comprar_e_pagar(navegador):
        resposta = comprar(navegador, dados, lembrar_cliente=True)
        assert resposta.status_code == 201
        criado = resposta.json()
        pagamento = (
            f"/api/unidades/bh/pedidos/{criado['codigo_publico']}/simular-pagamento/"
        )
        assert navegador.post(pagamento, {}, format="json").status_code == 200
        return criado

    primeiro = comprar_e_pagar(cliente)
    segundo = comprar_e_pagar(cliente)
    mesmo_telefone = comprar_e_pagar(outro_navegador)
    assert comprar(cliente, dados, lembrar_cliente=True).status_code == 201

    assert "pedidos_recentes" not in cliente.get(URL).json()["cliente"]
    historico = cliente.get(URL, {"incluir_pedidos": "1"}).json()["cliente"][
        "pedidos_recentes"
    ]
    assert [pedido["numero"] for pedido in historico] == [
        segundo["numero"],
        primeiro["numero"],
    ]
    assert historico[0]["itens"] == [
        {
            "produto_id": dados["itens"][0]["produto_id"],
            "nome": "Espresso",
            "preco": "10.00",
            "quantidade": 2,
            "observacao": "",
            "adicionais": [],
        }
    ]
    assert "codigo_publico" not in historico[0]
    assert "pagamento" not in historico[0]
    outros = outro_navegador.get(URL, {"incluir_pedidos": "1"}).json()["cliente"][
        "pedidos_recentes"
    ]
    assert [pedido["numero"] for pedido in outros] == [mesmo_telefone["numero"]]
    assert APIClient().get(URL, {"incluir_pedidos": "1"}).json() == {"cliente": None}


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


def test_adicionar_e_editar_enderecos_preserva_as_opcoes_e_os_pedidos(compra_bh):
    unidade, dados = compra_bh
    cliente = APIClient()
    primeira = comprar(
        cliente, dados, lembrar_cliente=True, tipo_entrega="entrega", endereco=ENDERECO
    )
    assert primeira.status_code == 201
    casa = cliente.get(URL).json()["cliente"]["enderecos"][0]
    trabalho = {**ENDERECO, "numero": "45", "complemento": "Recepção"}
    segunda = comprar(
        cliente, dados, lembrar_cliente=True, tipo_entrega="entrega", endereco=trabalho
    )
    assert segunda.status_code == 201
    perfil = cliente.get(URL).json()["cliente"]
    assert perfil["endereco"] == trabalho
    assert [escolha["endereco"] for escolha in perfil["enderecos"]] == [
        trabalho,
        ENDERECO,
    ]
    trabalho_salvo = perfil["enderecos"][0]
    casa_editada = {**ENDERECO, "complemento": "Apartamento 301"}
    assert (
        comprar(
            cliente,
            dados,
            lembrar_cliente=True,
            tipo_entrega="entrega",
            endereco=casa_editada,
            endereco_salvo_id=casa["id"],
        ).status_code
        == 201
    )
    perfil = cliente.get(URL).json()["cliente"]
    assert perfil["endereco"] == casa_editada
    assert perfil["enderecos"] == [
        {"id": casa["id"], "endereco": casa_editada},
        trabalho_salvo,
    ]
    assert (
        Pedido.objetos.por_unidade(unidade)
        .get(codigo_publico=primeira.json()["codigo_publico"])
        .endereco
        == ENDERECO
    )


def test_id_de_endereco_de_outro_navegador_nao_da_acesso_ao_endereco(compra_bh):
    _, dados = compra_bh
    cliente = APIClient()
    assert (
        comprar(
            cliente,
            dados,
            lembrar_cliente=True,
            tipo_entrega="entrega",
            endereco=ENDERECO,
        ).status_code
        == 201
    )
    outro = APIClient()
    outro_endereco = {**ENDERECO, "numero": "10"}
    casa = cliente.get(URL).json()["cliente"]["enderecos"][0]
    assert (
        comprar(
            outro,
            dados,
            lembrar_cliente=True,
            tipo_entrega="entrega",
            endereco=outro_endereco,
            endereco_salvo_id=casa["id"],
        ).status_code
        == 201
    )
    assert cliente.get(URL).json()["cliente"]["enderecos"] == [casa]
    perfil = outro.get(URL).json()["cliente"]
    assert [escolha["endereco"] for escolha in perfil["enderecos"]] == [outro_endereco]
    assert perfil["enderecos"][0]["id"] != casa["id"]


def test_repeticao_da_adicao_nao_duplica_nem_troca_o_ultimo_endereco(compra_bh):
    _, dados = compra_bh
    cliente = APIClient()
    extras = {"lembrar_cliente": True, "tipo_entrega": "entrega"}
    chave = str(uuid4())
    primeira = comprar(
        cliente, dados, **extras, chave_checkout=chave, endereco=ENDERECO
    )
    trabalho = {**ENDERECO, "numero": "45"}
    assert comprar(cliente, dados, **extras, endereco=trabalho).status_code == 201
    repeticao = comprar(
        cliente, dados, **extras, chave_checkout=chave, endereco=ENDERECO
    )
    assert repeticao.status_code == primeira.status_code == 201
    assert repeticao.json()["codigo_publico"] == primeira.json()["codigo_publico"]
    perfil = cliente.get(URL).json()["cliente"]
    assert perfil["endereco"] == trabalho
    assert [escolha["endereco"] for escolha in perfil["enderecos"]] == [
        trabalho,
        ENDERECO,
    ]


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


def _emissor_de_link(unidade, papel):
    usuario = Usuario.objects.create_user(username=papel)
    VinculoUsuarioUnidade.objects.create(usuario=usuario, unidade=unidade, papel=papel)
    equipe = APIClient()
    equipe.force_authenticate(usuario)
    return equipe


def test_atendente_nao_emite_acesso_pessoal_do_cliente(compra_bh, settings):
    unidade, _ = compra_bh
    emitir_link(compra_bh, settings)
    pedido = Pedido.objetos.por_unidade(unidade).get()
    equipe = _emissor_de_link(unidade, PapelUsuarioUnidade.ATENDENTE)
    url = f"/api/administracao/unidades/bh/pedidos/{pedido.id}/link-cliente/"
    assert equipe.post(url).status_code == 403


def test_reemissao_revoga_link_anterior(compra_bh, settings):
    unidade, _ = compra_bh
    anterior = emitir_link(compra_bh, settings)
    pedido = Pedido.objetos.por_unidade(unidade).get()
    equipe = _emissor_de_link(unidade, PapelUsuarioUnidade.ADMIN_GERAL)
    url = f"/api/administracao/unidades/bh/pedidos/{pedido.id}/link-cliente/"
    assert equipe.post(url).status_code == 201
    assert (
        APIClient()
        .post(URL + "entrar/", {"codigo": anterior}, format="json")
        .status_code
        == 404
    )


def test_emissao_tem_limite_por_usuario(compra_bh, settings):
    cache.clear()
    unidade, _ = compra_bh
    emitir_link(compra_bh, settings)
    pedido = Pedido.objetos.por_unidade(unidade).get()
    equipe = _emissor_de_link(unidade, PapelUsuarioUnidade.ADMIN_GERAL)
    url = f"/api/administracao/unidades/bh/pedidos/{pedido.id}/link-cliente/"
    for _ in range(5):
        assert equipe.post(url).status_code == 201
    assert equipe.post(url).status_code == 429
    cache.clear()


def test_cancelamento_bloqueia_link_existente_e_nova_emissao(compra_bh, settings):
    from pedidos.models import EstadoPedido

    unidade, _ = compra_bh
    codigo = emitir_link(compra_bh, settings)
    pedido = Pedido.objetos.por_unidade(unidade).get()
    pedido.estado = EstadoPedido.CANCELADO
    pedido.save()
    equipe = _emissor_de_link(unidade, PapelUsuarioUnidade.ADMIN_GERAL)
    url = f"/api/administracao/unidades/bh/pedidos/{pedido.id}/link-cliente/"
    assert (
        APIClient().post(URL + "entrar/", {"codigo": codigo}, format="json").status_code
        == 404
    )
    assert equipe.post(url).status_code == 404


def test_link_administrativo_nao_busca_endereco_por_telefone(compra_bh, settings):
    unidade, dados = compra_bh
    emitir_link(compra_bh, settings)
    original = Pedido.objetos.por_unidade(unidade).get()
    navegador = APIClient()
    codigo = comprar(
        navegador, dados, tipo_entrega="entrega", endereco={**ENDERECO, "numero": "999"}
    ).json()["codigo_publico"]
    navegador.post(f"/api/unidades/bh/pedidos/{codigo}/simular-pagamento/")
    equipe = _emissor_de_link(unidade, PapelUsuarioUnidade.ADMIN_GERAL)
    url = f"/api/administracao/unidades/bh/pedidos/{original.pk}/link-cliente/"
    acesso = equipe.post(url).json()["caminho"].split("#cliente=")[1]
    outro = APIClient()
    assert (
        outro.post(URL + "entrar/", {"codigo": acesso}, format="json").status_code
        == 204
    )
    assert outro.get(URL).json()["cliente"]["endereco"] == ENDERECO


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
