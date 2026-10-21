"""Prova de que o pedido foi feito neste aparelho.

O link de acompanhamento pode circular; o botão "Receber no WhatsApp" só vale no
navegador que fez a compra. O cookie é assinado, HttpOnly e guarda só os códigos
públicos dos pedidos recentes.
"""

from datetime import timedelta

from django.conf import settings
from django.core import signing

NOME_COOKIE_PEDIDOS = "belo_pedidos_bh"
SAL = "mensagens.pedidos-do-aparelho"
DURACAO = timedelta(days=7)
LIMITE = 10


def ler_pedidos_do_aparelho(request) -> list[str]:
    valor = request.COOKIES.get(NOME_COOKIE_PEDIDOS, "")
    if not valor:
        return []
    try:
        pedidos = signing.loads(valor, salt=SAL, max_age=int(DURACAO.total_seconds()))
    except signing.BadSignature:
        return []
    return [codigo for codigo in pedidos if isinstance(codigo, str)]


def registrar_pedido_no_aparelho(resposta, request, codigo_publico: str) -> None:
    anteriores = [
        codigo
        for codigo in ler_pedidos_do_aparelho(request)
        if codigo != codigo_publico
    ]
    pedidos = [codigo_publico, *anteriores][:LIMITE]
    resposta.set_cookie(
        NOME_COOKIE_PEDIDOS,
        signing.dumps(pedidos, salt=SAL),
        max_age=int(DURACAO.total_seconds()),
        httponly=True,
        secure=settings.SESSION_COOKIE_SECURE,
        samesite="Lax",
        path="/api/",
    )
