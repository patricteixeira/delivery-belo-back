"""Fronteira com o WhatsApp.

O domínio conversa com `CanalWhatsapp`; o SDK ou HTTP da Meta vai viver só na
implementação real, que entra quando o número for vinculado. Até lá, o canal falso
registra a intenção de enviar e nunca abre conexão.
"""

import hashlib
import hmac
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Protocol
from uuid import uuid4

from django.conf import settings
from django.core.cache import cache


@dataclass(frozen=True)
class MensagemEntrada:
    identificador: str
    numero_cliente: str  # E.164 com "+"
    texto: str  # vazio para áudio, foto, figurinha
    recebida_em: datetime
    eco: bool = False  # enviada pela equipe no aplicativo (coexistência)
    identificador_numero_negocio: str = ""  # phone_number_id da Meta


def serializar_entrada(entrada: MensagemEntrada) -> dict:
    """Forma que atravessa a fila do Celery (JSON)."""
    return {**asdict(entrada), "recebida_em": entrada.recebida_em.isoformat()}


def desserializar_entrada(dados: dict) -> MensagemEntrada:
    return MensagemEntrada(
        **{**dados, "recebida_em": datetime.fromisoformat(dados["recebida_em"])}
    )


class CanalWhatsapp(Protocol):
    def enviar_texto(self, numero_e164: str, texto: str) -> str: ...

    def verificar_assinatura(self, corpo: bytes, assinatura: str) -> bool: ...


class CanalWhatsappIndisponivel(RuntimeError):
    pass


def _assinatura_valida(corpo: bytes, assinatura: str) -> bool:
    segredo = settings.SEGREDO_WEBHOOK_WHATSAPP
    if not segredo or not assinatura:
        return False
    esperada = hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(assinatura, f"sha256={esperada}")


# O banco guarda o texto com o código do link mascarado. Para o simulador mostrar
# o link clicável, o canal falso mantém o texto real só em cache, por um dia.
DURACAO_TEXTO_FALSO_SEGUNDOS = 24 * 60 * 60


def obter_texto_enviado_falso(identificador: str) -> str | None:
    return cache.get(f"whatsapp-falso:{identificador}")


class CanalWhatsappFalso:
    """Desenvolvimento, teste e homologação: nada sai do servidor."""

    def enviar_texto(self, numero_e164: str, texto: str) -> str:
        identificador = f"falso-{uuid4().hex}"
        cache.set(
            f"whatsapp-falso:{identificador}", texto, DURACAO_TEXTO_FALSO_SEGUNDOS
        )
        return identificador

    def verificar_assinatura(self, corpo: bytes, assinatura: str) -> bool:
        return _assinatura_valida(corpo, assinatura)


CANAIS: dict[str, type] = {"falso": CanalWhatsappFalso}


def obter_canal() -> CanalWhatsapp:
    nome = settings.CANAL_WHATSAPP
    if not nome:
        raise CanalWhatsappIndisponivel(
            "CANAL_WHATSAPP vazio: o bot de WhatsApp está desligado."
        )
    if nome == "falso" and not settings.PERMITIR_CANAL_WHATSAPP_FALSO:
        raise CanalWhatsappIndisponivel(
            "CANAL_WHATSAPP=falso é exclusivo de desenvolvimento, teste e "
            "homologação; produção exige o canal real."
        )
    if nome not in CANAIS:
        raise CanalWhatsappIndisponivel(
            f"CANAL_WHATSAPP={nome!r} não corresponde a nenhum canal conhecido. "
            f"Conhecidos: {', '.join(sorted(CANAIS))}."
        )
    if nome != "falso" and not settings.SEGREDO_WEBHOOK_WHATSAPP:
        raise CanalWhatsappIndisponivel("SEGREDO_WEBHOOK_WHATSAPP é obrigatório.")
    return CANAIS[nome]()
