"""Fronteira com o WhatsApp.

O domínio conversa com `CanalWhatsapp`. O canal Meta usa a Cloud API; o falso
registra a intenção de enviar e nunca abre conexão.
"""

import hashlib
import hmac
import http.client
import json
import re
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
    identificador_destinatario: str = ""  # wa_id original, preservado para responder
    primeiro_nome_perfil: str = ""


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


class FalhaEnvioWhatsapp(RuntimeError):
    """Falha segura para os registros e para a nova tentativa da tarefa."""


class CanalWhatsappMeta:
    """Cloud API com origem fixa, prazo de conexão e sem seguir redirecionamentos."""

    def __init__(self):
        self.token = settings.TOKEN_ACESSO_WHATSAPP
        self.identificador_numero = settings.IDENTIFICADOR_NUMERO_WHATSAPP
        self.versao = settings.VERSAO_API_WHATSAPP
        if not re.fullmatch(r"[!-~]+", self.token):
            raise CanalWhatsappIndisponivel(
                "TOKEN_ACESSO_WHATSAPP ausente ou inválido."
            )
        if not re.fullmatch(r"[0-9]+", self.identificador_numero):
            raise CanalWhatsappIndisponivel(
                "IDENTIFICADOR_NUMERO_WHATSAPP deve ser numérico."
            )
        if not re.fullmatch(r"v[0-9]+\.[0-9]+", self.versao):
            raise CanalWhatsappIndisponivel(
                "VERSAO_API_WHATSAPP deve ter o formato vXX.X."
            )
        if not settings.TOKEN_VERIFICACAO_WHATSAPP:
            raise CanalWhatsappIndisponivel("TOKEN_VERIFICACAO_WHATSAPP é obrigatório.")

    def verificar_assinatura(self, corpo: bytes, assinatura: str) -> bool:
        return _assinatura_valida(corpo, assinatura)

    def enviar_texto(self, numero_e164: str, texto: str) -> str:
        corpo = json.dumps(
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": numero_e164.removeprefix("+"),
                "type": "text",
                "text": {"body": texto, "preview_url": False},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        conexao = http.client.HTTPSConnection("graph.facebook.com", timeout=10)
        try:
            conexao.request(
                "POST",
                f"/{self.versao}/{self.identificador_numero}/messages",
                body=corpo,
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                },
            )
            resposta = conexao.getresponse()
            dados = resposta.read(65536)
        except (OSError, http.client.HTTPException):
            raise FalhaEnvioWhatsapp(
                "Falha na conexão com a Meta; tente novamente."
            ) from None
        finally:
            conexao.close()
        try:
            carga = json.loads(dados)
        except (ValueError, UnicodeDecodeError):
            carga = {}
        if not 200 <= resposta.status < 300:
            erro = carga.get("error", {}) if isinstance(carga, dict) else {}
            codigo = erro.get("code") if isinstance(erro, dict) else None
            codigo = codigo if isinstance(codigo, int) else "não informado"
            # A mensagem do provedor pode repetir token, telefone ou texto privado.
            raise FalhaEnvioWhatsapp(
                f"A Meta recusou o envio: HTTP {resposta.status}, código {codigo}."
            )
        try:
            identificador = carga["messages"][0]["id"]
        except (KeyError, IndexError, TypeError):
            identificador = None
        if not isinstance(identificador, str) or not 1 <= len(identificador) <= 128:
            raise FalhaEnvioWhatsapp(
                "A Meta não devolveu um identificador de mensagem válido."
            )
        return identificador


CANAIS: dict[str, type] = {"falso": CanalWhatsappFalso, "meta": CanalWhatsappMeta}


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
