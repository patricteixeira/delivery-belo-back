"""Tradução dos webhooks da Cloud API da Meta para o domínio.

`messages` traz o que o cliente escreveu; `smb_message_echoes` traz o que a equipe
respondeu pelo aplicativo WhatsApp Business (coexistência). Status de entrega e
leitura não interessam ao bot. Conferir os nomes dos campos de eco na documentação
de coexistência da Meta quando o número for vinculado.
"""

import logging
import re
from datetime import UTC, datetime
from unicodedata import normalize

from .canal import MensagemEntrada
from .telefones import normalizar_numero_whatsapp

registro = logging.getLogger(__name__)


def registrar_status_meta(carga: dict) -> None:
    """Diagnóstico de entrega sem registrar telefone, texto nem erro do provedor."""
    for entrada in carga.get("entry", []):
        for mudanca in entrada.get("changes", []):
            for estado in mudanca.get("value", {}).get("statuses", []):
                if estado.get("status") == "failed":
                    for erro in estado.get("errors", []):
                        codigo = erro.get("code")
                        if isinstance(codigo, int):
                            registro.warning(
                                "WhatsApp não entregue pela Meta; código=%s.",
                                codigo,
                            )


def _texto(mensagem: dict) -> str:
    # Áudio, foto e figurinha chegam sem texto, mas contam como mensagem.
    return (mensagem.get("text") or {}).get("body", "")


def _momento(mensagem: dict) -> datetime:
    return datetime.fromtimestamp(int(mensagem["timestamp"]), tz=UTC)


def _primeiro_nome_perfil(nome: object) -> str:
    if not isinstance(nome, str):
        return ""
    palavras = normalize("NFC", nome).split(maxsplit=1)
    primeiro_nome = palavras[0] if palavras else ""
    if len(primeiro_nome) <= 40 and re.fullmatch(
        r"[^\W\d_]+(?:[-'\u2019][^\W\d_]+)*", primeiro_nome
    ):
        return primeiro_nome
    return ""


def _nomes_por_identificador(contatos: object) -> dict[str, str]:
    nomes = {}
    if not isinstance(contatos, list):
        return nomes
    for contato in contatos:
        if not isinstance(contato, dict):
            continue
        identificador = contato.get("wa_id")
        perfil = contato.get("profile")
        if isinstance(identificador, str) and isinstance(perfil, dict):
            primeiro_nome = _primeiro_nome_perfil(perfil.get("name"))
            if primeiro_nome:
                nomes[identificador] = primeiro_nome
    return nomes


def interpretar_webhook_meta(carga: dict) -> list[MensagemEntrada]:
    entradas: list[MensagemEntrada] = []
    for registro in carga.get("entry", []):
        for mudanca in registro.get("changes", []):
            valor = mudanca.get("value", {})
            numero_negocio = valor.get("metadata", {}).get("phone_number_id", "")
            if mudanca.get("field") == "messages":
                lista, campo_cliente, eco = valor.get("messages", []), "from", False
            elif mudanca.get("field") == "smb_message_echoes":
                lista, campo_cliente, eco = valor.get("message_echoes", []), "to", True
            else:
                continue
            nomes = {} if eco else _nomes_por_identificador(valor.get("contacts"))
            entradas.extend(
                MensagemEntrada(
                    identificador=mensagem["id"],
                    numero_cliente=normalizar_numero_whatsapp(mensagem[campo_cliente]),
                    texto=_texto(mensagem),
                    recebida_em=_momento(mensagem),
                    eco=eco,
                    identificador_numero_negocio=numero_negocio,
                    identificador_destinatario=mensagem[campo_cliente],
                    primeiro_nome_perfil=nomes.get(mensagem[campo_cliente], ""),
                )
                for mensagem in lista
            )
    return entradas
