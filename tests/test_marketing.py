import re
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.core import mail
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from cardapio.models import Categoria, Produto
from mensagens.canal import MensagemEntrada
from mensagens.servicos import registrar_mensagem_recebida
from pedidos.models import EstadoPedido, Pedido
from pedidos.servicos import CupomInvalido, ItemSolicitado, criar_pedido
from unidades.models import PapelUsuarioUnidade, Unidade, VinculoUsuarioUnidade

pytestmark = pytest.mark.django_db
PAINEL = "/api/administracao/unidades/bh/marketing/"
PUBLICO = "/api/unidades/bh/marketing/"
DADOS = {
    "nome": "Ana",
    "telefone": "31999999999",
    "email": "ana@example.org",
    "consentimento": True,
}
CAMPANHA = {
    "assunto": "Café da casa",
    "mensagem": "Venha para o café!",
    "segmento": "todos",
    "total_revisado": 1,
    "percentual": 15,
}


@pytest.fixture
def loja(settings, django_user_model, client):
    cache.clear()
    settings.MARKETING_REMETENTE = "loja@example.org"
    unidade = Unidade.objects.create(
        slug="bh", nome="Belô BH", numero_whatsapp="+5531988888888"
    )
    gerente = django_user_model.objects.create_user(username="gerente")
    VinculoUsuarioUnidade.objects.create(
        unidade=unidade, usuario=gerente, papel=PapelUsuarioUnidade.GERENTE_UNIDADE
    )
    client.force_login(gerente)
    return unidade


def enviar(client, rota, dados, esperado=200):
    resposta = client.post(rota, dados, content_type="application/json")
    assert resposta.status_code == esperado, resposta.content[:240]
    return resposta.json()


def processar():
    from marketing.tarefas import processar_marketing

    processar_marketing()


def confirmar(client, **dados):
    enviar(client, PUBLICO, {**DADOS, **dados}, 202)
    processar()
    token = mail.outbox[-1].body.split("#confirmar=")[1].split()[0]
    enviar(client, PUBLICO + "confirmar/", {"token": token})
    return token


def test_perfil_marketing_so_gerencia_campanhas_da_unidade(
    client, loja, django_user_model
):
    from pedidos.servicos import PermissaoOperacionalNegada, aceitar_pedido

    confirmar(client)
    usuario = django_user_model.objects.create_user(username="marketing")
    vinculo = VinculoUsuarioUnidade.objects.create(
        unidade=loja, usuario=usuario, papel="marketing"
    )
    client.force_login(usuario)
    assert client.get(PAINEL).status_code == 200
    vinculo.full_clean()
    campanha = enviar(client, PAINEL, {**CAMPANHA, "chave": str(uuid4())}, 201)
    enviar(client, PAINEL + str(campanha["id"]) + "/encerrar/", {})

    Unidade.objects.create(slug="sp", nome="Outra loja")
    assert client.get(PAINEL.replace("/bh/", "/sp/")).status_code == 403
    for rota in (
        "pedidos/",
        "pedidos/historico/",
        "relatorios/financeiro/",
        "auditoria/",
        "perfil-publico/",
        "cardapio/",
        "disponibilidade-cardapio/",
        "cupons/",
        "pausa-cardapio/",
        "configuracao-entrega/",
        "configuracao-producao/",
    ):
        resposta = client.get("/api/administracao/unidades/bh/" + rota)
        assert resposta.status_code == 403, rota
    for rota in ("impressao/reservar/", "pedidos/1/aceitar/", "cupons/", "produtos/"):
        assert client.post("/api/administracao/unidades/bh/" + rota).status_code == 403
    pedido = Pedido.objetos.por_unidade(loja).create(
        unidade=loja,
        numero="1",
        cliente_nome="Ana",
        cliente_telefone=DADOS["telefone"],
        subtotal=10,
        total=10,
        tempo_estimado_min=10,
        tipo_entrega="retirada",
        data_operacional=timezone.localdate(),
        estado=EstadoPedido.CONFIRMADO,
    )
    with pytest.raises(PermissaoOperacionalNegada):
        aceitar_pedido(pedido_id=pedido.pk, unidade=loja, ator=usuario)
    vinculo.ativo = False
    vinculo.save()
    assert client.get(PAINEL).status_code == 403
    assert client.post(PAINEL).status_code == 403


def test_inscricao_exige_aceite_e_confirmacao_sem_importar_pedidos(client, loja):
    assert client.get(PAINEL).json()["contatos"] == []
    enviar(client, PUBLICO, {**DADOS, "consentimento": False}, 400)
    enviar(client, PUBLICO, {**DADOS, "aniversario": "31/02"}, 400)
    enviar(client, PUBLICO, DADOS, 202)
    assert client.get(PAINEL).json()["contatos"] == []
    processar()
    assert len(mail.outbox) == 1
    token = mail.outbox[0].body.split("#confirmar=")[1].split()[0]
    enviar(client, PUBLICO + "confirmar/", {"token": token + "x"}, 400)
    enviar(client, PUBLICO + "confirmar/", {"token": token})
    enviar(client, PUBLICO + "confirmar/", {"token": token}, 400)
    enviar(client, PUBLICO, {**DADOS, "nome": "Outro"}, 202)
    assert client.get(PAINEL).json()["contatos"][0]["nome"] == "Ana"
    assert client.get(PAINEL).json()["contatos"][0]["canal"] == "email"


def test_permissoes_e_configuracao(client, loja, settings):
    assert Client().get(PAINEL).status_code in (401, 403)
    Unidade.objects.create(slug="sp", nome="São Paulo")
    assert client.get(PAINEL.replace("/bh/", "/sp/")).status_code in (403, 404)
    settings.MARKETING_REMETENTE = ""
    assert client.get(PAINEL).json()["email_pronto"] is False
    enviar(client, PUBLICO, DADOS, 503)
    enviar(client, PAINEL, CAMPANHA, 503)
    VinculoUsuarioUnidade.objects.update(papel=PapelUsuarioUnidade.ATENDENTE)
    assert client.get(PAINEL).status_code == 403
    enviar(client, PAINEL, CAMPANHA, 403)


def test_envio_individual_descadastro_e_cupom_de_uso_unico(client, loja):
    token = confirmar(client)
    enviar(client, PAINEL, {**CAMPANHA, "percentual": 100}, 400)
    enviar(client, PAINEL, {**CAMPANHA, "assunto": "Oi\nBcc: teste"}, 400)
    dados = {**CAMPANHA, "chave": str(uuid4())}
    campanha = enviar(client, PAINEL, dados, 201)
    enviar(client, PAINEL, dados, 200)
    processar()
    processar()
    assert len(mail.outbox) == 2
    mensagem = mail.outbox[-1]
    assert mensagem.to == [DADOS["email"]]
    codigo = re.search(r"BELO-[A-Z0-9]+", mensagem.body)[0]
    categoria = Categoria.objetos.por_unidade(loja).create(unidade=loja, nome="Cafés")
    cafe = Produto.objetos.por_unidade(loja).create(
        unidade=loja, categoria=categoria, nome="Café", preco=Decimal("20")
    )
    dados_pedido = {
        "unidade": loja,
        "tipo_entrega": "retirada",
        "itens": [ItemSolicitado(cafe.id)],
        "cliente_nome": "Ana",
        "cupom_codigo": codigo,
    }
    with pytest.raises(CupomInvalido):
        criar_pedido(**dados_pedido, cliente_telefone="31988887777")
    pedido = criar_pedido(**dados_pedido, cliente_telefone=DADOS["telefone"])
    assert pedido.desconto == Decimal("3")
    pedido.estado = EstadoPedido.CONCLUIDO
    pedido.save()
    with pytest.raises(CupomInvalido):
        criar_pedido(**dados_pedido, cliente_telefone=DADOS["telefone"])
    resultado = client.get(PAINEL).json()["campanhas"][0]
    assert resultado["id"] == campanha["id"]
    assert resultado["enviados"] == resultado["resgates"] == 1
    enviar(client, PAINEL, {**CAMPANHA, "chave": str(uuid4())}, 201)
    sair = mensagem.body.split("#sair=")[1].split()[0]
    enviar(client, PUBLICO + "sair/", {"token": sair})
    enviar(client, PUBLICO + "confirmar/", {"token": token}, 400)
    processar()
    assert len(mail.outbox) == 2
    assert client.get(PAINEL).json()["contatos"] == []


def test_segmentos_excluem_quem_nunca_comprou_e_conferem_ultima_compra(client, loja):
    confirmar(client)
    assert client.get(PAINEL).json()["publicos"]["30"] == 0
    compra = Pedido.objetos.por_unidade(loja).create(
        unidade=loja,
        numero="1",
        cliente_nome="Ana",
        cliente_telefone="+5531999999999",
        subtotal=10,
        total=10,
        tempo_estimado_min=10,
        tipo_entrega="retirada",
        data_operacional=timezone.localdate() - timedelta(days=63),
        estado=EstadoPedido.CONCLUIDO,
    )
    totais = client.get(PAINEL).json()["publicos"]
    assert [totais[dias] for dias in ("30", "60", "90")] == [1, 1, 0]
    enviar(client, PAINEL, {**CAMPANHA, "segmento": "60", "chave": str(uuid4())}, 201)
    compra.data_operacional = timezone.localdate()
    compra.save()
    processar()
    assert len(mail.outbox) == 1


def test_aniversario_sem_repeticao_e_pausa(client, loja):
    confirmar(client, aniversario=timezone.localdate().strftime("%d/%m"))
    dados = {**CAMPANHA, "segmento": "aniversario", "chave": str(uuid4())}
    campanha = enviar(client, PAINEL, dados, 201)
    processar()
    processar()
    assert len(mail.outbox) == 2
    enviar(client, PAINEL, {**dados, "chave": str(uuid4())}, 400)
    enviar(client, PAINEL + str(campanha["id"]) + "/encerrar/", {})
    assert not client.get(PAINEL).json()["campanhas"][0]["ativa"]


def test_whatsapp_so_com_mensagem_explicita_e_saida_independente(client, loja):
    for texto, quantidade in [
        ("Oi", 0),
        ("Quero receber ofertas da Belô pelo WhatsApp", 1),
        ("SAIR", 0),
    ]:
        registrar_mensagem_recebida(
            unidade=loja,
            entrada=MensagemEntrada(
                str(uuid4()), "+5531999999999", texto, timezone.now()
            ),
        )
        dados = client.get(PAINEL).json()
        assert len(dados["contatos"]) == quantidade
        assert dados["publicos"]["todos"] == 0


def test_reinscricao_pendente_expirada_nao_bloqueia_fila(client, loja):
    from marketing.models import Inscricao

    confirmar(client)
    enviar(client, PAINEL, {**CAMPANHA, "chave": str(uuid4())}, 201)
    processar()
    sair = mail.outbox[-1].body.split("#sair=")[1].split()[0]
    enviar(client, PUBLICO + "sair/", {"token": sair})
    enviar(client, PUBLICO, DADOS, 202)
    Inscricao.objetos.por_unidade(loja).update(
        solicitada_em=timezone.now() - timedelta(days=2)
    )
    processar()
    assert client.get(PAINEL).json()["contatos"] == []


def test_provedor_recusou_e_nao_repete(client, loja, monkeypatch):
    confirmar(client)
    enviar(client, PAINEL, {**CAMPANHA, "chave": str(uuid4())}, 201)

    def recusar(*args, **kwargs):
        raise OSError("indisponível")

    monkeypatch.setattr(mail.EmailMessage, "send", recusar)
    processar()
    processar()
    assert client.get(PAINEL).json()["campanhas"][0]["falhas"] == 1


def test_desativa_campanha_pendente_e_exige_csrf(client, loja, django_user_model):
    confirmar(client)
    protegido = Client(enforce_csrf_checks=True)
    protegido.force_login(django_user_model.objects.get(username="gerente"))
    dados = {**CAMPANHA, "chave": str(uuid4())}
    enviar(protegido, PAINEL, dados, 403)
    campanha = enviar(client, PAINEL, dados, 201)
    enviar(client, PAINEL + str(campanha["id"]) + "/encerrar/", {})
    processar()
    assert len(mail.outbox) == 1
    assert client.get(PAINEL).json()["campanhas"][0]["cancelados"] == 1


def test_ofertas_whatsapp_saem_mesmo_se_envio_da_resposta_falhar(
    client, loja, monkeypatch
):
    def bot(texto):
        registrar_mensagem_recebida(
            unidade=loja,
            entrada=MensagemEntrada(
                str(uuid4()), "+5531999999999", texto, timezone.now()
            ),
        )

    bot("Quero receber ofertas da Belô pelo WhatsApp")

    def falhar(**kwargs):
        raise OSError("canal indisponível")

    monkeypatch.setattr("mensagens.servicos.enviar_mensagem", falhar)
    bot("SAIR")
    assert not client.get(PAINEL).json()["contatos"]


def test_nova_inscricao_nao_transfere_cupom_antigo(client, loja):
    from marketing.servicos import beneficio

    confirmar(client)
    enviar(client, PAINEL, {**CAMPANHA, "chave": str(uuid4())}, 201)
    processar()
    carta = mail.outbox[-1]
    codigo = re.search(r"BELO-[A-Z0-9]+", carta.body)[0]
    enviar(
        client, PUBLICO + "sair/", {"token": carta.body.split("#sair=")[1].split()[0]}
    )
    confirmar(client, telefone="31988887777")
    assert beneficio(loja, codigo, "+5531988887777") is None
    assert beneficio(loja, codigo, "+5531999999999") is not None


def test_exibe_campo_no_checkout_mesmo_sem_cupom_comum(client, loja):
    confirmar(client)
    campanha = enviar(client, PAINEL, {**CAMPANHA, "chave": str(uuid4())}, 201)
    rota = "/api/unidades/bh/informacoes/"
    assert client.get(rota).json().get("cupom_promocional_disponivel")
    enviar(client, PAINEL + str(campanha["id"]) + "/encerrar/", {})
    assert not client.get(rota).json().get("cupom_promocional_disponivel")


def test_envia_um_email_por_vez_sem_prender_fila_dos_pedidos(client, loja):
    confirmar(client)
    confirmar(client, email="outra@example.org", telefone="31999990000")
    enviar(
        client, PAINEL, {**CAMPANHA, "chave": str(uuid4()), "total_revisado": 2}, 201
    )
    processar()
    assert len(mail.outbox) == 3
    processar()
    assert len(mail.outbox) == 4
    assert {tuple(item.to) for item in mail.outbox[2:]} == {
        ("ana@example.org",),
        ("outra@example.org",),
    }


def test_inscricao_publica_protegida_e_corpo_invalido(client, loja):
    protegido = Client(enforce_csrf_checks=True)
    enviar(protegido, PUBLICO, DADOS, 403)
    enviar(client, PUBLICO + "sair/", [], 400)


def test_recusa_disparo_se_publico_mudou_desde_revisao(client, loja):
    confirmar(client)
    enviar(
        client, PAINEL, {**CAMPANHA, "chave": str(uuid4()), "total_revisado": 2}, 400
    )
    assert not client.get(PAINEL).json()["campanhas"]
