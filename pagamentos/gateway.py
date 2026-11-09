"""Fronteira entre o domínio de pagamento e o provedor de Pix.

O domínio conhece só a interface daqui. Trocar de provedor é reescrever este
arquivo — e nada mais. A implementação vigente é falsa e só é selecionável fora de
produção; em produção, a ausência de provedor real impede a aplicação de operar.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

from django.conf import settings
from django.utils import timezone

from .models import CobrancaFalsa

if TYPE_CHECKING:
    from .pagbank import GatewayPagBank


class GatewayPixIndisponivel(RuntimeError):
    pass


class CobrancaNaoEncontrada(LookupError):
    pass


class EstadoCobranca(StrEnum):
    PENDENTE = "pendente"
    APROVADA = "aprovada"
    EXPIRADA = "expirada"
    RECUSADA = "recusada"


@dataclass(frozen=True, slots=True)
class CobrancaCriada:
    identificador_gateway: str
    codigo_copia_e_cola: str
    expira_em: datetime


class GatewayPix(Protocol):
    def devolver_pix(
        self, identificador_gateway: str, valor: Decimal, *, chave_idempotencia: str
    ) -> str: ...
    def criar_cobranca(
        self,
        *,
        valor: Decimal,
        referencia: str,
        expira_em_segundos: int,
    ) -> CobrancaCriada: ...

    def consultar(self, identificador_gateway: str) -> EstadoCobranca: ...

    def solicitar_estorno(
        self,
        identificador_gateway: str,
        valor: Decimal,
    ) -> None: ...

    def verificar_assinatura(
        self,
        corpo: bytes,
        cabecalhos: Mapping[str, str],
    ) -> bool: ...


class GatewayPixFalso:
    """Provedor de mentira, para desenvolvimento e teste.

    `aprovar` e `expirar` existem só aqui: são o controle remoto que substitui a
    pessoa pagando de verdade.
    """

    def devolver_pix(
        self, identificador_gateway: str, valor: Decimal, *, chave_idempotencia: str
    ) -> str:
        self._obter(identificador_gateway)
        return f"falso-devolucao-{chave_idempotencia}"

    def criar_cobranca(
        self,
        *,
        valor: Decimal,
        referencia: str,
        expira_em_segundos: int,
    ) -> CobrancaCriada:
        identificador = f"falso-{uuid.uuid4().hex}"
        expira_em = timezone.now() + timedelta(seconds=expira_em_segundos)
        CobrancaFalsa.objects.create(
            identificador_gateway=identificador,
            estado=EstadoCobranca.PENDENTE.value,
            valor=valor,
            referencia=referencia,
            expira_em=expira_em,
        )
        return CobrancaCriada(
            identificador_gateway=identificador,
            codigo_copia_e_cola=f"00020126{identificador}5204000053039865802BR",
            expira_em=expira_em,
        )

    def consultar(self, identificador_gateway: str) -> EstadoCobranca:
        return EstadoCobranca(self._obter(identificador_gateway).estado)

    def solicitar_estorno(
        self,
        identificador_gateway: str,
        valor: Decimal,
    ) -> None:
        self._obter(identificador_gateway)

    def verificar_assinatura(
        self,
        corpo: bytes,
        cabecalhos: Mapping[str, str],
    ) -> bool:
        recebida = cabecalhos.get("X-Assinatura", "")
        if not recebida:
            return False
        segredo = settings.SEGREDO_WEBHOOK_PAGAMENTOS.encode()
        esperada = hmac.new(segredo, corpo, hashlib.sha256).hexdigest()
        return hmac.compare_digest(esperada.encode(), recebida.encode())

    def aprovar(self, identificador_gateway: str) -> None:
        self._mudar(identificador_gateway, EstadoCobranca.APROVADA)

    def expirar(self, identificador_gateway: str) -> None:
        self._mudar(identificador_gateway, EstadoCobranca.EXPIRADA)

    def _mudar(self, identificador_gateway: str, estado: EstadoCobranca) -> None:
        cobranca = self._obter(identificador_gateway)
        cobranca.estado = estado.value
        cobranca.save(update_fields=["estado"])

    def _obter(self, identificador_gateway: str) -> CobrancaFalsa:
        try:
            return CobrancaFalsa.objects.get(
                identificador_gateway=identificador_gateway
            )
        except CobrancaFalsa.DoesNotExist as erro:
            raise CobrancaNaoEncontrada(identificador_gateway) from erro


GATEWAYS: dict[str, type] = {"falso": GatewayPixFalso}


def ambiente_pagamento_ativo():
    return settings.PAGBANK_AMBIENTE if settings.GATEWAY_PIX == "pagbank" else ""


def obter_gateway(identificador: str | None = None) -> GatewayPix | GatewayPagBank:
    """Devolve o provedor configurado.

    Sem `GATEWAY_PIX` a aplicação não opera pagamento. O erro é explícito e cedo:
    silêncio aqui viraria pedido sem cobrança em produção.
    """
    nome = settings.GATEWAY_PIX
    if identificador and identificador.startswith("falso-"):
        nome = "falso"
    if nome == "pagbank":
        from .pagbank import GatewayPagBank

        return GatewayPagBank()
    if nome == "falso" and not settings.PERMITIR_GATEWAY_PIX_FALSO:
        raise GatewayPixIndisponivel(
            "GATEWAY_PIX=falso é exclusivo de desenvolvimento e teste; "
            "produção exige um provedor real."
        )
    if nome not in GATEWAYS:
        raise GatewayPixIndisponivel(
            f"GATEWAY_PIX={nome!r} não corresponde a nenhum provedor conhecido. "
            f"Conhecidos: {', '.join(sorted(GATEWAYS))}."
        )
    if not settings.SEGREDO_WEBHOOK_PAGAMENTOS:
        raise GatewayPixIndisponivel("SEGREDO_WEBHOOK_PAGAMENTOS é obrigatório.")
    return GATEWAYS[nome]()
