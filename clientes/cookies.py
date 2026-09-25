from django.conf import settings

from .servicos import DURACAO_NAVEGADOR

NOME_COOKIE = "belo_cliente_bh"


def aplicar_cookie_cliente(resposta, codigo):
    if codigo is None:
        return
    if not codigo:
        resposta.delete_cookie(NOME_COOKIE, path="/api/", samesite="Lax")
        return
    resposta.set_cookie(
        NOME_COOKIE,
        codigo,
        max_age=int(DURACAO_NAVEGADOR.total_seconds()),
        httponly=True,
        secure=settings.SESSION_COOKIE_SECURE,
        samesite="Lax",
        path="/api/",
    )
