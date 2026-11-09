"""Integração com Pedidos e Pagamentos do PagBank."""

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.utils.dateparse import parse_datetime

from .gateway import EstadoCobranca, GatewayPixIndisponivel
from .models import MetodoPagamento

ORIGENS = {
    "sandbox": "https://sandbox.api.pagseguro.com",
    "producao": "https://api.pagseguro.com",
}
ESTADOS = {
    "WAITING": EstadoCobranca.PENDENTE,
    "IN_ANALYSIS": EstadoCobranca.PENDENTE,
    "AUTHORIZED": EstadoCobranca.PENDENTE,
    "PAID": EstadoCobranca.APROVADA,
    "DECLINED": EstadoCobranca.RECUSADA,
    "CANCELED": EstadoCobranca.RECUSADA,
}
TIPOS = {MetodoPagamento.PIX: "PIX", MetodoPagamento.CARTAO_CREDITO: "CREDIT_CARD"}


def identificador_pagbank(valor, prefixo="ORDE"):
    return (
        isinstance(valor, str)
        and re.fullmatch(
            rf"{prefixo}_[0-9a-fA-F]{{8}}(?:-[0-9a-fA-F]{{4}}){{3}}-[0-9a-fA-F]{{12}}",
            valor,
        )
        is not None
    )


def _centavos(valor):
    return int(valor * 100)


def _chave(finalidade, referencia):
    return hashlib.sha256(f"belo:{finalidade}:{referencia}".encode()).hexdigest()


class SemRedirecionamento(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class CobrancaPagBank:
    identificador: str
    estado: EstadoCobranca
    referencia: str
    tipo: str
    valor_centavos: int
    moeda: str
    valor_pago_centavos: int
    valor_devolvido_centavos: int
    pix: str
    expira_em: datetime | None

    def corresponde(self, pagamento):
        return (
            self.referencia == pagamento.pedido.codigo_publico
            and self.tipo == TIPOS[pagamento.metodo]
            and self.moeda == "BRL"
            and self.valor_centavos == _centavos(pagamento.valor)
        )

    def pagamento_integral(self):
        return (
            self.valor_pago_centavos == self.valor_centavos
            and self.valor_devolvido_centavos == 0
        )


class GatewayPagBank:
    def __init__(self):
        self.ambiente = settings.PAGBANK_AMBIENTE
        self.token = settings.PAGBANK_TOKEN
        self.url_webhook = settings.PAGBANK_URL_WEBHOOK
        destino = urlsplit(self.url_webhook)
        if (
            self.ambiente not in ORIGENS
            or (self.ambiente == "sandbox") != settings.PERMITIR_PAGBANK_SANDBOX
            or not self.token
            or destino.scheme != "https"
            or not destino.hostname
            or destino.username is not None
        ):
            raise GatewayPixIndisponivel("Configuração do PagBank incompleta.")
        if not settings.PAGBANK_CHAVE_PUBLICA_CARTAO:
            raise GatewayPixIndisponivel("PAGBANK_CHAVE_PUBLICA_CARTAO é obrigatória.")
        if self.ambiente == "producao" and self._chave_webhook() is None:
            raise GatewayPixIndisponivel("PAGBANK_CHAVE_PUBLICA_WEBHOOK inválida.")

    def _requisitar(self, metodo, caminho, corpo=None, *, chave=None):
        cabecalhos = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "User-Agent": "BeloDelivery/1.0",
        }
        if chave:
            cabecalhos["x-idempotency-key"] = chave
        dados = None
        if corpo is not None:
            cabecalhos["Content-Type"] = "application/json"
            dados = json.dumps(corpo).encode()
        requisicao = Request(
            ORIGENS[self.ambiente] + caminho,
            dados,
            cabecalhos,
            method=metodo,
        )
        try:
            with build_opener(SemRedirecionamento()).open(
                requisicao, timeout=6
            ) as resposta:
                documento = json.loads(resposta.read(512 * 1024))
        except (HTTPError, URLError, OSError, ValueError) as erro:
            status = f" (HTTP {erro.code})" if isinstance(erro, HTTPError) else ""
            raise GatewayPixIndisponivel(f"Falha na API PagBank{status}.") from None
        if not isinstance(documento, dict):
            raise GatewayPixIndisponivel("Resposta inválida da API PagBank.")
        return documento

    def criar_pedido(self, pagamento, dados):
        pedido = pagamento.pedido
        referencia = pedido.codigo_publico
        corpo = {
            "reference_id": referencia,
            "customer": {
                "name": pedido.cliente_nome,
                "tax_id": dados["cpf"],
                "email": dados["email"],
            },
            "items": [
                {
                    "reference_id": referencia,
                    "name": f"Pedido Belô Café {pedido.numero}",
                    "quantity": 1,
                    "unit_amount": _centavos(pedido.total),
                }
            ],
            "notification_urls": [self.url_webhook],
        }
        pix = pagamento.metodo == MetodoPagamento.PIX
        if pix:
            corpo["charges"] = [
                self._dados_cobranca(
                    pagamento,
                    {
                        "type": "PIX",
                        "pix": {
                            "expiration_date": pagamento.expira_em.isoformat(
                                timespec="seconds"
                            )
                        },
                    },
                )
            ]
        resposta = self._requisitar(
            "POST",
            "/orders",
            corpo,
            chave=_chave("pedido", referencia),
        )
        identificador = resposta.get("id")
        if not identificador_pagbank(identificador):
            raise GatewayPixIndisponivel("Pedido inválido retornado pelo PagBank.")
        cobranca = self._ler_cobranca(resposta, identificador) if pix else None
        if pix and cobranca is None:
            raise GatewayPixIndisponivel("Cobrança Pix ausente na resposta PagBank.")
        return identificador, cobranca

    def pagar_com_cartao(self, pagamento, cartao_criptografado):
        identificador = pagamento.identificador_gateway
        if not identificador_pagbank(identificador):
            raise GatewayPixIndisponivel("Identificador de pedido PagBank inválido.")
        metodo = {
            "type": "CREDIT_CARD",
            "capture": True,
            "installments": 1,
            "card": {"encrypted": cartao_criptografado},
        }
        resposta = self._requisitar(
            "POST",
            f"/orders/{identificador}/pay",
            {"charges": [self._dados_cobranca(pagamento, metodo)]},
            chave=_chave("cobranca", identificador),
        )
        cobranca = self._ler_cobranca(resposta, identificador)
        if cobranca is None:
            raise GatewayPixIndisponivel("Cobrança ausente na resposta PagBank.")
        return cobranca

    @staticmethod
    def _dados_cobranca(pagamento, metodo):
        return {
            "reference_id": pagamento.pedido.codigo_publico,
            "description": f"Pedido Belô Café {pagamento.pedido.numero}",
            "amount": {"value": _centavos(pagamento.valor), "currency": "BRL"},
            "payment_method": metodo,
        }

    def consultar(self, identificador):
        if not identificador_pagbank(identificador):
            raise GatewayPixIndisponivel("Identificador de pedido PagBank inválido.")
        resposta = self._requisitar("GET", f"/orders/{identificador}")
        return self._ler_cobranca(resposta, identificador)

    @staticmethod
    def _ler_cobranca(resposta, identificador):
        try:
            cobrancas = resposta.get("charges", [])
            if resposta["id"] != identificador or not isinstance(cobrancas, list):
                raise ValueError
            if not cobrancas:
                return None
            (cobranca,) = cobrancas
            if not identificador_pagbank(cobranca["id"], "CHAR"):
                raise ValueError
            valor = cobranca["amount"]
            metodo = cobranca["payment_method"]
            resumo = valor["summary"]
            vencimento = metodo.get("pix", {}).get("expiration_date")
            expira_em = parse_datetime(vencimento) if vencimento else None
            if expira_em is not None and expira_em.utcoffset() is None:
                raise ValueError
            return CobrancaPagBank(
                cobranca["id"],
                ESTADOS[cobranca["status"]],
                cobranca["reference_id"],
                metodo["type"],
                valor["value"],
                valor["currency"],
                resumo["paid"],
                resumo["refunded"],
                cobranca.get("qr_code", {}).get("text", ""),
                expira_em,
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            raise GatewayPixIndisponivel(
                "Cobrança inválida retornada pelo PagBank."
            ) from None

    def devolver(self, pagamento, valor, *, chave_idempotencia):
        if pagamento.ambiente_pagbank != self.ambiente:
            raise GatewayPixIndisponivel(
                "A cobrança pertence a outro ambiente PagBank."
            )
        cobranca = self.consultar(pagamento.identificador_gateway)
        if (
            cobranca is None
            or not cobranca.corresponde(pagamento)
            or cobranca.valor_pago_centavos != _centavos(pagamento.valor)
        ):
            raise GatewayPixIndisponivel(
                "Pagamento PagBank indisponível para devolução."
            )
        anterior = _centavos(pagamento.valor_devolvido)
        esperado = anterior + _centavos(valor)
        if cobranca.valor_devolvido_centavos == esperado:
            return cobranca.identificador
        if cobranca.valor_devolvido_centavos != anterior:
            raise GatewayPixIndisponivel("Valor devolvido no PagBank divergente.")
        resposta = self._requisitar(
            "POST",
            f"/charges/{cobranca.identificador}/cancel",
            {"amount": {"value": _centavos(valor)}},
            chave=_chave("estorno", chave_idempotencia),
        )
        try:
            confirmado = resposta["amount"]["summary"]["refunded"]
        except (KeyError, TypeError):
            confirmado = None
        if resposta.get("id") != cobranca.identificador or confirmado != esperado:
            raise GatewayPixIndisponivel("O PagBank ainda não confirmou a devolução.")
        return cobranca.identificador

    @staticmethod
    def _chave_webhook():
        try:
            chave = serialization.load_der_public_key(
                base64.b64decode(settings.PAGBANK_CHAVE_PUBLICA_WEBHOOK, validate=True)
            )
        except (ValueError, binascii.Error):
            return None
        return chave if isinstance(chave, ec.EllipticCurvePublicKey) else None

    @classmethod
    def verificar_assinatura(cls, corpo, cabecalhos):
        assinaturas = cabecalhos.get("x-payload-signature", "")
        if not assinaturas:
            return False
        chave = cls._chave_webhook()
        if chave is None:
            return False
        for assinatura in assinaturas.split(","):
            try:
                chave.verify(
                    base64.b64decode(assinatura.strip(), validate=True),
                    corpo,
                    ec.ECDSA(hashes.SHA256()),
                )
            except (ValueError, binascii.Error, InvalidSignature):
                continue
            return True
        return False
