from datetime import timedelta
from uuid import uuid4

import pytest
from django.core import mail
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from pedidos.models import Pedido
from tests.test_cliente_lembrado import comprar
from tests.test_marketing_agencia import BASE, CARTA, PUBLICO, executar, post
from unidades.models import Unidade, VinculoUsuarioUnidade

pytest_plugins = ["tests.test_checkout_homologacao"]
pytestmark = pytest.mark.django_db
VISITAS = PUBLICO + "visitas/"
CLIENTES = BASE + "clientes/"


@pytest.fixture
def equipe(compra_bh, django_user_model, settings):
    settings.MARKETING_SOMENTE_META = True
    settings.MARKETING_REMETENTE = "teste@example.org"
    unidade, _ = compra_bh
    usuario = django_user_model.objects.create_user(username="agencia")
    VinculoUsuarioUnidade.objects.create(
        usuario=usuario, unidade=unidade, papel="marketing"
    )
    painel = Client()
    painel.force_login(usuario)
    return painel


def test_agencia_prepara_edita_e_remove_sem_disparar(equipe, settings):
    conteudo = {
        "canal_meta": "instagram",
        "fase": "pronta",
        "assunto": "Café",
        "mensagem": "Vem pra Belô!",
    }
    rota = BASE + "rascunhos/"
    post(equipe, rota, {**conteudo, "mensagem": ""}, 400)
    post(equipe, rota, {**conteudo, "link_destino": "http://example.org"}, 400)
    campanha = post(equipe, rota, conteudo, 201)
    painel = equipe.get(BASE).json()
    assert painel["somente_meta"]
    assert not painel["email_pronto"]
    assert not painel.get("remetente", {}).get("ativo")
    assert painel["rascunhos"][0]["canal_meta"] == "instagram"
    editar = rota + str(campanha["id"]) + "/"
    post(equipe, editar, {**conteudo, "fase": "rascunho", "canal_meta": "facebook"})
    assert equipe.get(BASE).json()["rascunhos"][0]["canal_meta"] == "facebook"
    post(equipe, BASE + "previa/", CARTA, 503)
    post(equipe, BASE, {**CARTA, "chave": str(uuid4()), "total_revisado": 0}, 503)
    post(equipe, PUBLICO, {}, 503)
    executar()
    assert not mail.outbox
    assert equipe.delete(editar).status_code == 204


def test_nao_envia_previa_pendente_apos_mudar_para_meta(equipe, settings):
    settings.MARKETING_SOMENTE_META = False
    post(equipe, BASE + "previa/", CARTA, 202)
    settings.MARKETING_SOMENTE_META = True
    executar()
    assert not mail.outbox
    VinculoUsuarioUnidade.objects.update(papel="gerente_unidade")
    post(equipe, BASE + "remetente/", {"acao": "desconectar"}, 503)


def test_visita_opcional_sem_identificacao_e_revogacao(equipe, compra_bh, client):
    _, dados = compra_bh
    evento = {"produto_id": dados["itens"][0]["produto_id"]}
    assert client.get(VISITAS).json()["escolha"] is None
    post(client, VISITAS, evento, 403)
    post(client, VISITAS, {"permitir": False})
    post(client, VISITAS, evento, 403)
    assert post(equipe, CLIENTES, {})["total"] == 0
    post(client, VISITAS, {"permitir": True})
    assert client.get(VISITAS).json()["escolha"] is True
    post(client, VISITAS, {**evento, "telefone": "31999990000"}, 400)
    post(client, VISITAS, {"produto_id": 999999}, 404)
    post(client, VISITAS, evento)
    post(client, VISITAS, evento)
    assert post(equipe, CLIENTES, {"filtro": "comprou"})["total"] == 0
    lista = post(equipe, CLIENTES, {"filtro": "viu_sem_comprar", "busca": "espresso"})
    pessoa = lista["clientes"][0]
    assert not pessoa["telefone"]
    assert pessoa["nome"].startswith("Visitante")
    assert pessoa["visitas"] == 1
    assert not pessoa["canais"]
    assert (
        post(equipe, CLIENTES, {"pessoa": pessoa["id"]})["historico"][0]["produto"]
        == "Espresso"
    )
    post(client, VISITAS, {"permitir": False})
    assert post(equipe, CLIENTES, {})["total"] == 0
    post(client, VISITAS, evento, 403)


def test_pedido_pendente_compra_e_nova_visita_sem_compra(equipe, compra_bh):
    unidade, dados = compra_bh
    navegador = APIClient()
    post(navegador, VISITAS, {"permitir": True})
    evento = {"produto_id": dados["itens"][0]["produto_id"]}
    post(navegador, VISITAS, evento)
    assert comprar(navegador, dados, lembrar_cliente=True).status_code == 201
    lista = post(equipe, CLIENTES, {"filtro": "viu_sem_comprar"})
    assert lista["total"] == 1
    pessoa = lista["clientes"][0]
    assert pessoa["nome"] == "Pessoa Teste"
    assert pessoa["telefone"].endswith("31999990000")
    assert pessoa["compras"] == 0
    assert pessoa["visitas"] == 1
    assert not pessoa["canais"]
    compras = Pedido.objetos.por_unidade(unidade)
    compras.update(estado="concluido")
    assert post(equipe, CLIENTES, {"filtro": "viu_sem_comprar"})["total"] == 0
    assert (
        post(equipe, CLIENTES, {"filtro": "comprou", "busca": "(31) 99999-0000"})[
            "total"
        ]
        == 1
    )
    detalhes = post(equipe, CLIENTES, {"pessoa": pessoa["id"]})
    assert len(detalhes["historico"]) == 2
    pedido = next(item for item in detalhes["historico"] if item["tipo"] == "pedido")
    assert pedido["itens"] == ["2 x Espresso"]
    assert pedido["total"] == "20.00"
    assert "endereco" not in pedido
    assert "codigo_publico" not in pedido
    compras.update(criado_em=timezone.now() - timedelta(minutes=10))
    post(navegador, VISITAS, evento)
    assert (
        post(equipe, CLIENTES, {"filtro": "viu_sem_comprar"})["clientes"][0]["compras"]
        == 1
    )
    post(navegador, VISITAS, {"permitir": False})
    assert post(equipe, CLIENTES, {})["clientes"][0]["visitas"] == 0


def test_historico_anterior_inclui_cancelados_e_respeita_permissoes(equipe, compra_bh):
    unidade, dados = compra_bh
    assert comprar(APIClient(), dados).status_code == 201
    Pedido.objetos.por_unidade(unidade).update(estado="cancelado")
    assert post(equipe, CLIENTES, {"filtro": "sem_compra"})["total"] == 1
    assert post(equipe, CLIENTES, {"filtro": "comprou"})["total"] == 0
    assert post(equipe, CLIENTES, {"filtro": "viu_sem_comprar"})["total"] == 0
    Unidade.objects.create(slug="sp", nome="Outra")
    assert equipe.post(CLIENTES.replace("/bh/", "/sp/"), {}).status_code in (403, 404)
    assert Client().post(CLIENTES, {}).status_code in (401, 403)
    VinculoUsuarioUnidade.objects.update(papel="cozinha")
    assert equipe.post(CLIENTES, {}).status_code in (403, 404)
    assert (
        Client(enforce_csrf_checks=True).post(VISITAS, {"permitir": True}).status_code
        == 403
    )


def test_autorizacoes_ficam_na_busca_e_nao_no_carregamento_inicial(equipe, compra_bh):
    from marketing.models import Inscricao

    unidade, _ = compra_bh
    registro = Inscricao.objetos.por_unidade(unidade).create(
        unidade=unidade,
        nome="Ana",
        canal="whatsapp",
        destino="+5531990000000",
        solicitada_em=timezone.now(),
        confirmada_em=timezone.now(),
        consentimento="ofertas-whatsapp-v1",
    )
    assert not equipe.get(BASE).json().get("contatos")
    resposta = post(equipe, CLIENTES, {"filtro": "autorizou"})
    assert resposta["clientes"][0]["canais"] == [
        {"canal": "whatsapp", "destino": registro.destino}
    ]
    registro.revogada_em = timezone.now()
    registro.save()
    assert post(equipe, CLIENTES, {"filtro": "autorizou"})["total"] == 0


def test_expira_visitas_e_preserva_pedidos(equipe, compra_bh, client):
    from marketing.models import PermissaoVisitas, VisitaProduto
    from marketing.tarefas import expirar_visitas

    unidade, dados = compra_bh
    assert comprar(APIClient(), dados).status_code == 201
    post(client, VISITAS, {"permitir": True})
    evento = {"produto_id": dados["itens"][0]["produto_id"]}
    post(client, VISITAS, evento)
    assert post(equipe, CLIENTES, {})["total"] == 2
    PermissaoVisitas.objetos.por_unidade(unidade).update(
        criado_em=timezone.now() - timedelta(days=91)
    )
    post(client, VISITAS, evento, 403)
    assert post(equipe, CLIENTES, {})["total"] == 1
    expirar_visitas()
    assert not VisitaProduto.objetos.por_unidade(unidade).exists()
    assert Pedido.objetos.por_unidade(unidade).count() == 1


def test_cliente_do_bot_sem_pedido_e_visita_com_permissao(equipe, compra_bh, client):
    from clientes.servicos import emitir_link_bot
    from mensagens.models import Contato

    unidade, dados = compra_bh
    contato = Contato.objetos.por_unidade(unidade).create(
        unidade=unidade,
        numero_e164="+5531991234567",
        primeiro_contato_em=timezone.now(),
        ultima_mensagem_cliente_em=timezone.now(),
    )
    pessoa = post(equipe, CLIENTES, {"filtro": "sem_compra"})["clientes"][0]
    assert pessoa["telefone"] == contato.numero_e164
    assert not pessoa["canais"]
    assert pessoa["visitas"] == 0
    codigo = emitir_link_bot(contato=contato).split("#cliente=")[1]
    assert (
        client.post(
            "/api/unidades/bh/cliente/entrar/",
            {"codigo": codigo},
            content_type="application/json",
        ).status_code
        == 204
    )
    post(client, VISITAS, {"permitir": True})
    post(client, VISITAS, {"produto_id": dados["itens"][0]["produto_id"]})
    lista = post(equipe, CLIENTES, {})
    assert lista["total"] == 1
    assert lista["clientes"][0]["id"] == pessoa["id"]
    assert lista["clientes"][0]["visitas"] == 1
    assert not lista["clientes"][0]["canais"]


def test_contato_apenas_com_email_nao_herda_visitas_de_outra_pessoa(
    equipe, compra_bh, client
):
    from marketing.models import Inscricao

    unidade, dados = compra_bh
    Inscricao.objetos.por_unidade(unidade).create(
        unidade=unidade,
        nome="Lia",
        canal="email",
        destino="lia@example.org",
        solicitada_em=timezone.now(),
        confirmada_em=timezone.now(),
        consentimento="ofertas-email-v1",
    )
    post(client, VISITAS, {"permitir": True})
    post(client, VISITAS, {"produto_id": dados["itens"][0]["produto_id"]})
    pessoa = post(equipe, CLIENTES, {"busca": "Lia"})["clientes"][0]
    assert not pessoa["telefone"]
    assert pessoa["nome"] == "Lia"
    assert post(equipe, CLIENTES, {"pessoa": pessoa["id"]})["historico"] == []


PERMITIR_ACOES = {"permitir": True, "versao": "interacoes-v2"}


def test_permissao_antiga_nao_autoriza_detalhes(equipe, client):
    lote = {"eventos": [{"tipo": "abrir_sacola", "codigo": str(uuid4())}]}
    post(client, VISITAS, lote, 403)
    post(client, VISITAS, {"permitir": True})
    assert not client.get(VISITAS).json().get("detalhada")
    post(client, VISITAS, lote, 403)
    post(client, VISITAS, PERMITIR_ACOES)
    assert client.get(VISITAS).json()["detalhada"]
    post(client, VISITAS, lote)
    pessoa = post(equipe, CLIENTES, {})["clientes"][0]
    assert pessoa["visitas"] == 0
    assert post(equipe, CLIENTES, {"filtro": "viu_sem_comprar"})["total"] == 0
    assert not post(equipe, CLIENTES, {"pessoa": pessoa["id"]})["historico"]
    registro = post(
        equipe, CLIENTES, {"pessoa": pessoa["id"], "incluir_interacoes": True}
    )["historico"][0]
    assert registro["acao"] == "Abrir sacola"
    post(client, VISITAS, {"permitir": False})
    post(client, VISITAS, lote, 403)
    assert post(equipe, CLIENTES, {})["total"] == 0


def test_tempo_cliques_e_movimentos_vinculados_ao_pedido(
    equipe, compra_bh, monkeypatch
):
    _, dados = compra_bh
    navegador = APIClient()
    produto = dados["itens"][0]["produto_id"]
    post(navegador, VISITAS, PERMITIR_ACOES)

    def evento(tipo, **campos):
        return {"tipo": tipo, "codigo": str(uuid4()), "produto_id": produto, **campos}

    visita = evento("visita", tempo_ms=2500)
    lote = {
        "eventos": [
            visita,
            evento("ampliar_foto"),
            evento("adicionar", quantidade=3),
            evento("retirar", quantidade=2),
        ]
    }
    post(navegador, VISITAS, lote)
    post(navegador, VISITAS, {"eventos": [dict(visita, tempo_ms=72340)]})
    post(navegador, VISITAS, lote)
    hora_pedido = timezone.now() + timedelta(seconds=80)
    monkeypatch.setattr(timezone, "now", lambda: hora_pedido)
    assert comprar(navegador, dados, lembrar_cliente=True).status_code == 201
    for filtro in ("viu_sem_comprar", "adicionou", "retirou", "clicou"):
        pessoa = post(equipe, CLIENTES, {"busca": "espresso", "filtro": filtro})[
            "clientes"
        ][0]
        assert pessoa["visitas"] == 1
        assert pessoa["sem_compra"] == 1
        assert pessoa["nome"] == "Pessoa Teste"
    eventos = post(
        equipe, CLIENTES, {"pessoa": pessoa["id"], "incluir_interacoes": True}
    )["historico"]
    assert [e["tipo"] for e in eventos] == [
        "pedido",
        "retirar",
        "adicionar",
        "clique",
        "visita",
    ]
    assert eventos[1]["quantidade"] == 2
    assert eventos[2]["quantidade"] == 3
    assert eventos[3]["acao"] == "Ampliar foto"
    assert eventos[4]["tempo_ms"] == 72340
    assert all(e["produto"] == "Espresso" for e in eventos[1:])
    post(navegador, VISITAS, {"permitir": False})
    assert len(post(equipe, CLIENTES, {"pessoa": pessoa["id"]})["historico"]) == 1


def test_lote_so_aceita_acoes_conhecidas_sem_dados_livres(equipe, compra_bh, client):
    _, dados = compra_bh
    post(client, VISITAS, PERMITIR_ACOES)
    item = {
        "tipo": "adicionar",
        "codigo": str(uuid4()),
        "produto_id": dados["itens"][0]["produto_id"],
        "quantidade": 2,
    }
    for campos in (
        {"quantidade": 0},
        {"tipo": "texto"},
        {"observacao": "segredo"},
        {"telefone": "31"},
        {"tempo_ms": 1},
        {"codigo": "x"},
        {"tipo": "visita", "tempo_ms": -1},
    ):
        post(client, VISITAS, {"eventos": [item, {**item, **campos}]}, 400)
    post(client, VISITAS, {"eventos": [{**item, "produto_id": 999999}]}, 404)
    post(client, VISITAS, {"eventos": [item] * 21}, 400)
    assert post(equipe, CLIENTES, {})["total"] == 0
