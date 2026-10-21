"""Tradução dos webhooks da Cloud API da Meta para o domínio.

`messages` traz o que o cliente escreveu; `smb_message_echoes` traz o que a equipe
respondeu pelo aplicativo WhatsApp Business (coexistência). Status de entrega e
leitura não interessam ao bot. Conferir os nomes dos campos de eco na documentação
de coexistência da Meta quando o número for vinculado.
"""

from datetime import UTC, datetime

from .canal import MensagemEntrada
from .telefones import normalizar_numero_whatsapp


def _texto(mensagem: dict) -> str:
    # Áudio, foto e figurinha chegam sem texto, mas contam como mensagem.
    return (mensagem.get("text") or {}).get("body", "")


def _momento(mensagem: dict) -> datetime:
    return datetime.fromtimestamp(int(mensagem["timestamp"]), tz=UTC)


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
            entradas.extend(
                MensagemEntrada(
                    identificador=mensagem["id"],
                    numero_cliente=normalizar_numero_whatsapp(mensagem[campo_cliente]),
                    texto=_texto(mensagem),
                    recebida_em=_momento(mensagem),
                    eco=eco,
                    identificador_numero_negocio=numero_negocio,
                )
                for mensagem in lista
            )
    return entradas
