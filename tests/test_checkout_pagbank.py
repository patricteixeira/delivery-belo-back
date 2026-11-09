import base64
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from cardapio.models import Categoria, Produto
from pagamentos.gateway import GatewayPixIndisponivel
from pagamentos.models import Pagamento
from pagamentos.pagbank import GatewayPagBank
from pagamentos.servicos import conciliar_evento_pagamento
from pedidos.models import Pedido
from unidades.models import Unidade

ORDEM = "ORDE_12345678-1234-1234-1234-123456789012"
COBRANCA = "CHAR_12345678-1234-1234-1234-123456789012"


@pytest.fixture
def compra(settings, monkeypatch, db):
    cache.clear()
    settings.GATEWAY_PIX = "pagbank"
    settings.PAGBANK_AMBIENTE = "sandbox"
    settings.PAGBANK_TOKEN = "token-de-teste"
    settings.PAGBANK_URL_WEBHOOK = "https://belo.example/api/webhooks/pagamentos/"
    settings.PAGBANK_CHAVE_PUBLICA_CARTAO = "chave-publica-de-teste"
    monkeypatch.setattr(
        "unidades.servicos.timezone.now", lambda: datetime(2026, 9, 4, 15, tzinfo=UTC)
    )
    unidade = Unidade.objects.create(
        nome="Belô BH",
        slug="bh",
        horarios_funcionamento=[{"dia_semana": 4, "abre": "08:00", "fecha": "18:00"}],
    )
    categoria = Categoria.objetos.por_unidade(unidade).create(
        unidade=unidade, nome="Café"
    )
    produto = Produto.objetos.por_unidade(unidade).create(
        unidade=unidade,
        categoria=categoria,
        nome="Espresso",
        preco="10.00",
    )
    yield {
        "slug_unidade": "bh",
        "tipo_entrega": "retirada",
        "cliente_nome": "Maria Silva",
        "cliente_telefone": "31999990000",
        "chave_checkout": str(uuid4()),
        "total_conferido": "20.00",
        "itens": [{"produto_id": produto.id, "quantidade": 2}],
        "dados_pagamento": {
            "metodo": "pix",
            "cpf": "529.982.247-25",
            "email": "maria@example.com",
        },
    }
    cache.clear()


def _checkout(compra):
    return APIClient().post("/api/pedidos/", compra, format="json")


def test_pagbank_identifica_o_cliente_http(compra, monkeypatch):
    servidor = Mock()
    servidor.open.return_value = BytesIO(
        json.dumps({"id": ORDEM, "charges": []}).encode()
    )
    monkeypatch.setattr("pagamentos.pagbank.build_opener", lambda *_: servidor)

    GatewayPagBank().consultar(ORDEM)

    requisicao = servidor.open.call_args.args[0]
    assert requisicao.get_header("User-agent") == "BeloDelivery/1.0"


def test_consulta_de_pedido_sem_cobranca_aceita_resposta_sem_charges(
    compra, monkeypatch
):
    requisitar = Mock(return_value={"id": ORDEM})
    monkeypatch.setattr(GatewayPagBank, "_requisitar", requisitar)

    assert GatewayPagBank().consultar(ORDEM) is None


def _resposta_cobranca(cobranca, estado, *, valor_pago=0):
    return {
        "id": ORDEM,
        "charges": [
            {
                **cobranca,
                "id": COBRANCA,
                "status": estado,
                "amount": {
                    **cobranca["amount"],
                    "summary": {"paid": valor_pago, "refunded": 0},
                },
                "qr_code": {"text": "000201-pix"},
            }
        ],
    }


def test_pix_e_conciliacao_do_valor_real(compra, monkeypatch):
    estado = "WAITING"
    valor_pago = 0
    cobranca = None

    def requisitar(self, metodo, caminho, corpo=None, *, chave=None):
        nonlocal cobranca
        if caminho == "/orders":
            assert corpo["customer"]["tax_id"] == "52998224725"
            assert corpo["items"][0]["unit_amount"] == 2000
            assert chave
            cobranca = corpo["charges"][0]
            assert cobranca["payment_method"]["type"] == "PIX"
            assert cobranca["amount"] == {"value": 2000, "currency": "BRL"}
        else:
            assert metodo == "GET"
            assert caminho == f"/orders/{ORDEM}"
        return (
            _resposta_cobranca(cobranca, estado, valor_pago=valor_pago)
            if cobranca
            else {
                "id": ORDEM,
                "charges": [],
            }
        )

    monkeypatch.setattr("pagamentos.pagbank.GatewayPagBank._requisitar", requisitar)
    resposta = _checkout(compra)
    assert resposta.status_code == 201, resposta.data
    assert resposta.data["pagamento"]["pix"] == "000201-pix"
    assert resposta.data["estado"] == "criado"
    estado, valor_pago = "PAID", 1999
    conciliar_evento_pagamento(ORDEM)
    assert Pedido.objetos.sem_escopo().get().estado == "criado"
    estado, valor_pago = "PAID", 2000
    conciliar_evento_pagamento(ORDEM)
    conciliar_evento_pagamento(ORDEM)
    assert Pedido.objetos.sem_escopo().get().estado == "confirmado"


def test_cartao_com_resposta_perdida_recupera_sem_recobrar(compra, monkeypatch):
    compra["dados_pagamento"].update(
        metodo="cartao_credito",
        cartao_criptografado="A" * 256,
    )
    cobranca = None

    def requisitar(self, metodo, caminho, corpo=None, *, chave=None):
        nonlocal cobranca
        if caminho == "/orders":
            return {"id": ORDEM}
        if metodo == "POST":
            assert cobranca is None
            cobranca = corpo["charges"][0]
            assert cobranca["payment_method"]["card"] == {"encrypted": "A" * 256}
            raise GatewayPixIndisponivel("Timeout")
        if cobranca is None:
            return {"id": ORDEM, "charges": []}
        return _resposta_cobranca(cobranca, "PAID", valor_pago=2000)

    monkeypatch.setattr("pagamentos.pagbank.GatewayPagBank._requisitar", requisitar)
    assert _checkout(compra).status_code == 503
    assert Pedido.objetos.sem_escopo().count() == 1
    resposta = _checkout(compra)
    assert resposta.status_code == 201, resposta.data
    assert resposta.data["estado"] == "confirmado"
    assert Pagamento.objetos.sem_escopo().get().metodo == "cartao_credito"
    assert "A" * 256 not in str(resposta.data)


def test_cartao_com_resposta_incerta_nao_expira_sem_posicao_do_pagbank(
    compra, monkeypatch
):
    compra["dados_pagamento"].update(
        metodo="cartao_credito", cartao_criptografado="A" * 256
    )

    def requisitar(self, metodo, caminho, corpo=None, *, chave=None):
        if caminho == "/orders":
            return {"id": ORDEM}
        if metodo == "POST":
            raise GatewayPixIndisponivel("Timeout")
        return {"id": ORDEM, "charges": []}

    monkeypatch.setattr("pagamentos.pagbank.GatewayPagBank._requisitar", requisitar)
    assert _checkout(compra).status_code == 503
    agora = timezone.now()
    monkeypatch.setattr("django.utils.timezone.now", lambda: agora + timedelta(days=1))
    conciliar_evento_pagamento(ORDEM, expirar_vencido=True)
    assert Pagamento.objetos.sem_escopo().get().estado == "pendente"
    assert Pedido.objetos.sem_escopo().get().estado == "criado"


def test_webhook_pagbank_verifica_corpo_original_e_so_enfileira_id(compra, settings):
    chave = ec.generate_private_key(ec.SECP256R1())
    chave_publica = chave.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    settings.PAGBANK_CHAVE_PUBLICA_WEBHOOK = base64.b64encode(chave_publica).decode()
    corpo = json.dumps({"id": ORDEM, "charges": [{"status": "PAID"}]}).encode()
    assinatura = base64.b64encode(chave.sign(corpo, ec.ECDSA(hashes.SHA256()))).decode()
    cliente = APIClient()
    with patch("pagamentos.visoes.processar_evento_pagamento.delay") as enviar:
        for dados, esperado in [(corpo + b" ", 401), (corpo, 200)]:
            resposta = cliente.post(
                "/api/webhooks/pagamentos/",
                dados,
                content_type="application/json",
                HTTP_X_PAYLOAD_SIGNATURE=f"invalid-base64, {assinatura}",
            )
            assert resposta.status_code == esperado
        enviar.assert_called_once_with(ORDEM)


def test_exige_documento_valido_e_chave_de_checkout(compra):
    compra["dados_pagamento"]["cpf"] = "00000000000"
    assert _checkout(compra).status_code == 400
    compra["dados_pagamento"]["cpf"] = "52998224725"
    del compra["chave_checkout"]
    assert _checkout(compra).status_code == 400
    assert Pedido.objetos.sem_escopo().count() == 0


def test_pagbank_recupera_estorno_sem_devolver_duas_vezes(compra, monkeypatch):
    cobranca = None
    devolvido = 0

    def requisitar(self, metodo, caminho, corpo=None, *, chave=None):
        nonlocal cobranca, devolvido
        if caminho == "/orders":
            cobranca = corpo["charges"][0]
        if caminho == f"/charges/{COBRANCA}/cancel":
            assert devolvido == 0
            assert chave
            devolvido = corpo["amount"]["value"]
            raise GatewayPixIndisponivel("Resposta do estorno perdida")
        resposta = _resposta_cobranca(cobranca, "PAID", valor_pago=2000)
        resposta["charges"][0]["amount"]["summary"]["refunded"] = devolvido
        return resposta

    monkeypatch.setattr("pagamentos.pagbank.GatewayPagBank._requisitar", requisitar)
    assert _checkout(compra).status_code == 201
    pagamento = Pagamento.objetos.sem_escopo().get()
    gateway = GatewayPagBank()
    with pytest.raises(GatewayPixIndisponivel, match="Resposta do estorno perdida"):
        gateway.devolver(pagamento, Decimal("5.00"), chave_idempotencia="parcial")
    assert (
        gateway.devolver(
            pagamento,
            Decimal("5.00"),
            chave_idempotencia="parcial",
        )
        == COBRANCA
    )
