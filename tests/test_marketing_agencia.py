import re
from datetime import timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone
from PIL import Image

from unidades.models import Unidade, VinculoUsuarioUnidade

pytestmark = pytest.mark.django_db
BASE = "/api/administracao/unidades/bh/marketing/"
PUBLICO = "/api/unidades/bh/marketing/"
CONTA = BASE + "remetente/"
CARTA = {
    "segmento": "todos",
    "assunto": "Café da semana",
    "mensagem": "Café <quentinho>",
    "botao": "Ver oferta",
    "link_destino": "https://belocafeteria.com.br/",
    "percentual": 15,
}


def post(client, caminho, dados, esperado=200):
    resposta = client.post(caminho, dados, content_type="application/json")
    assert resposta.status_code == esperado, resposta.content[:200]
    return resposta.json()


def executar():
    from marketing.tarefas import processar_marketing

    processar_marketing()


@pytest.fixture
def agencia(settings, client, django_user_model, tmp_path):
    cache.clear()
    settings.MARKETING_REMETENTE = ""
    settings.MARKETING_CHAVE = Fernet.generate_key().decode()
    settings.DIRETORIO_FOTOS = str(tmp_path)
    unidade = Unidade.objects.create(slug="bh", nome="Belô BH")
    usuario = django_user_model.objects.create_user(username="marketing")
    VinculoUsuarioUnidade.objects.create(
        unidade=unidade, usuario=usuario, papel="marketing"
    )
    client.force_login(usuario)
    return unidade


@pytest.fixture
def gestao(agencia):
    VinculoUsuarioUnidade.objects.filter(unidade=agencia).update(
        papel="gerente_unidade"
    )
    return agencia


def test_marketing_usa_envio_da_loja_sem_administrar_a_conexao(
    agencia, client, dados, settings
):
    for acao in (
        dados,
        {"acao": "ativar", "codigo": "01234567"},
        {"acao": "desconectar"},
    ):
        post(client, CONTA, acao, 403)
    info = client.get(BASE).json()
    assert not info["email_pronto"]
    assert not info["remetente"]["configuravel"]
    assert "provedores" not in info["remetente"]
    settings.MARKETING_REMETENTE = "equipe@example.org"
    info = client.get(BASE).json()
    assert info["email_pronto"]
    assert info["remetente"]["ativo"] == "equipe@example.org"
    post(client, BASE + "previa/", CARTA, 202)
    executar()
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["equipe@example.org"]
    assert client.get(BASE).json()["remetente"]["previa"] == "enviado"


@pytest.fixture
def dados():
    return {
        "acao": "testar",
        "provedor": "brevo",
        "email": "equipe@example.org",
        "usuario": "equipe",
        "segredo": uuid4().hex,
    }


@pytest.fixture
def caixa(monkeypatch):
    from django.core.mail.backends.locmem import EmailBackend as Local
    from django.core.mail.backends.smtp import EmailBackend

    conexoes = []

    def enviar(conexao, mensagens):
        assert conexao.host == "smtp-relay.brevo.com"
        assert conexao.use_tls
        assert conexao.port == 587
        for mensagem in mensagens:
            mensagem.connection = None
        conexoes.append(conexao)
        return Local().send_messages(mensagens)

    monkeypatch.setattr(EmailBackend, "send_messages", enviar)
    return conexoes


def solicitar_codigo(client, dados):
    post(client, CONTA, dados, 202)
    executar()
    carta = mail.outbox[-1]
    assert carta.to == [dados["email"]]
    return re.search(r"\b[0-9]{8}\b", carta.body)[0]


def test_conexao_teste_privado_ativacao_e_desconexao(gestao, client, dados, caixa):
    from marketing.models import Remetente

    codigo = solicitar_codigo(client, dados)
    assert caixa[0].password == dados["segredo"]
    info = client.get(BASE).json()
    assert info["remetente"]["estado"] == "enviado"
    assert dados["segredo"] not in str(info)
    assert codigo not in str(info)
    assert not client.get(PUBLICO).json()["email_pronto"]
    post(client, CONTA, dados, 429)
    assert post(client, CONTA, {"acao": "ativar", "codigo": codigo})["confirmado"]
    post(client, CONTA, {"acao": "ativar", "codigo": codigo}, 400)
    assert client.get(PUBLICO).json()["email_pronto"]
    assert dados["segredo"] not in str(
        Remetente.objetos.por_unidade(gestao).values().first()
    )
    assert dados["email"] not in str(client.get(PUBLICO).json())
    post(client, BASE + "previa/", CARTA, 202)
    executar()
    assert len(mail.outbox) == 2
    assert mail.outbox[-1].to == [dados["email"]]
    assert "TESTE" in mail.outbox[-1].subject
    assert "BELO-" not in mail.outbox[-1].body
    assert client.get(BASE).json()["campanhas"] == []
    post(client, CONTA, {"acao": "desconectar"})
    assert not client.get(PUBLICO).json()["email_pronto"]
    post(client, BASE + "previa/", CARTA, 503)


def test_sem_autorizacao_nao_ha_configuracao_ou_envio(
    gestao, client, dados, django_user_model
):
    Unidade.objects.create(slug="sp", nome="Outra unidade")
    post(client, CONTA.replace("/bh/", "/sp/"), dados, 403)
    protegido = Client(enforce_csrf_checks=True)
    protegido.force_login(django_user_model.objects.get(username="marketing"))
    post(protegido, CONTA, dados, 403)
    post(client, CONTA, {**dados, "provedor": "localhost"}, 400)
    post(client, CONTA, {**dados, "email": "x@y.com\nBcc: z@example.org"}, 400)
    VinculoUsuarioUnidade.objects.update(papel="atendente")
    for recurso in ["remetente", "previa", "rascunhos", "artes"]:
        post(client, BASE + recurso + "/", dados, 403)
    executar()
    assert not mail.outbox


def test_verificacao_expira_e_limita_tentativas(gestao, client, dados, caixa):
    from marketing.models import Remetente

    codigo = solicitar_codigo(client, dados)
    errado = str((int(codigo) + 1) % 100000000).zfill(8)
    for _ in range(5):
        assert not post(client, CONTA, {"acao": "ativar", "codigo": errado})[
            "confirmado"
        ]
    post(client, CONTA, {"acao": "ativar", "codigo": codigo}, 400)
    lista = Remetente.objetos.por_unidade(gestao)
    lista.update(solicitado_em=timezone.now() - timedelta(minutes=20))
    codigo = solicitar_codigo(client, dados)
    lista.update(solicitado_em=timezone.now() - timedelta(minutes=20))
    post(client, CONTA, {"acao": "ativar", "codigo": codigo}, 400)
    assert not client.get(PUBLICO).json()["email_pronto"]


def test_falha_ao_trocar_preserva_remetente_anterior(
    gestao, client, dados, caixa, monkeypatch
):
    from marketing.models import Remetente

    codigo = solicitar_codigo(client, dados)
    post(client, CONTA, {"acao": "ativar", "codigo": codigo})
    Remetente.objetos.por_unidade(gestao).update(
        solicitado_em=timezone.now() - timedelta(minutes=2)
    )

    def falhar(*args):
        raise OSError(dados["segredo"])

    monkeypatch.setattr(
        "django.core.mail.backends.smtp.EmailBackend.send_messages", falhar
    )
    post(client, CONTA, {**dados, "email": "nova@example.org"}, 202)
    executar()
    painel = client.get(BASE).json()
    assert painel["email_pronto"]
    assert painel["remetente"]["estado"] == "falha"
    assert painel["remetente"]["ativo"] == dados["email"]
    assert dados["segredo"] not in str(painel)


def test_rascunhos_editaveis_sem_remetente_e_sem_disparo(agencia, client):
    rota = BASE + "rascunhos/"
    registro = post(client, rota, {"assunto": "Minha ideia"}, 201)
    editar = rota + str(registro["id"]) + "/"
    post(client, editar, CARTA)
    painel = client.get(BASE).json()
    assert painel["rascunhos"][0]["mensagem"] == CARTA["mensagem"]
    assert not painel["campanhas"]
    post(client, rota, {**CARTA, "link_destino": "javascript:alert(1)"}, 400)
    post(client, rota, {**CARTA, "arte": str(uuid4())}, 400)
    assert client.delete(editar).status_code == 204
    assert client.get(BASE).json()["rascunhos"] == []
    executar()
    assert not mail.outbox


def test_arte_local_e_envio_agendado_so_depois_da_hora(gestao, client, dados, caixa):
    from marketing.models import Campanha

    codigo = solicitar_codigo(client, dados)
    post(client, CONTA, {"acao": "ativar", "codigo": codigo})
    VinculoUsuarioUnidade.objects.filter(unidade=gestao).update(papel="marketing")
    post(
        client,
        PUBLICO,
        {
            "email": "ana@example.org",
            "nome": "Ana",
            "telefone": "31977776666",
            "consentimento": True,
        },
        202,
    )
    executar()
    token = mail.outbox[-1].body.split("#confirmar=")[1].split()[0]
    post(client, PUBLICO + "confirmar/", {"token": token})
    assert client.get(BASE).json()["publicos"]["novos"] == 1
    assert client.get(BASE).json()["publicos"]["recentes"] == 0
    rota = BASE + "artes/"
    assert (
        client.post(rota, {"arquivo": SimpleUploadedFile("x.jpg", b"abc")}).status_code
        == 400
    )
    foto = BytesIO()
    Image.new("RGB", (20, 30)).save(foto, "JPEG")
    arte = client.post(
        rota, {"arquivo": SimpleUploadedFile("cafe.jpg", foto.getvalue())}
    ).json()["arte"]
    assert Client().get(PUBLICO + "artes/" + arte + "/")["Content-Type"] == "image/jpeg"
    Unidade.objects.create(slug="sp", nome="Outra loja")
    assert (
        Client().get("/api/unidades/sp/marketing/artes/" + arte + "/").status_code
        == 404
    )
    modelo = {**CARTA, "arte": arte, "chave": str(uuid4()), "total_revisado": 1}
    post(client, BASE, {**modelo, "agendada_para": timezone.now().isoformat()}, 400)
    futuro = (timezone.now() + timedelta(days=1)).isoformat()
    post(client, BASE, {**modelo, "agendada_para": futuro}, 201)
    executar()
    assert len(mail.outbox) == 2
    Campanha.objetos.por_unidade(gestao).update(
        agendada_para=timezone.now() - timedelta(minutes=1)
    )
    executar()
    executar()
    assert len(mail.outbox) == 3
    carta = mail.outbox[-1]
    assert carta.to == ["ana@example.org"]
    html = carta.alternatives[0].content
    assert "Ver oferta" in html
    assert arte in html
    assert "&lt;quentinho&gt;" in html
    assert "#sair=" in html
    assert "BELO-" in html
    assert "https://belocafeteria.com.br/" in carta.body
