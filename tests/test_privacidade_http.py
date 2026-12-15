import pytest
from django.test import Client


@pytest.mark.django_db
@pytest.mark.parametrize(
    "caminho",
    [
        "/api/pedidos/codigo-privado-inexistente/",
        "/api/administracao/nao-existe/",
        "/api/webhooks/whatsapp/",
        "/api/autenticacao/csrf/",
        "/api/unidades/bh/cliente/",
        "/admin/login/",
    ],
)
def test_respostas_privadas_inclusive_erros_nao_podem_ser_armazenadas(caminho):
    resposta = Client().get(caminho)
    diretivas = resposta.headers.get("Cache-Control", "").split(", ")
    assert "private" in diretivas
    assert "no-store" in diretivas
    assert "public" not in diretivas
    assert "noindex" in resposta.headers.get("X-Robots-Tag", "")
    if caminho.startswith("/api/"):
        assert resposta.headers.get("Referrer-Policy") == "no-referrer"
