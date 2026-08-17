from django.contrib import admin
from django.urls import include, path

from cardapio.visoes import detalhar_produto_publico, listar_cardapio_publico
from unidades.visoes import (
    detalhar_informacoes_publicas_unidade,
    listar_unidades_publicas,
)

from .visoes import informar_saude

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/saude/", informar_saude, name="saude"),
    path("api/autenticacao/", include("contas.urls")),
    path("api/administracao/", include("unidades.urls_administrativas")),
    path("api/administracao/", include("cardapio.urls_administrativas")),
    path("api/administracao/", include("pedidos.urls")),
    path(
        "api/unidades/",
        listar_unidades_publicas,
        name="unidades-publicas",
    ),
    path(
        "api/unidades/<slug:slug_unidade>/informacoes/",
        detalhar_informacoes_publicas_unidade,
        name="informacoes-publicas-unidade",
    ),
    path(
        "api/unidades/<slug:slug_unidade>/cardapio/",
        listar_cardapio_publico,
        name="cardapio-publico",
    ),
    path(
        "api/unidades/<slug:slug_unidade>/produtos/<int:produto_id>/",
        detalhar_produto_publico,
        name="produto-publico",
    ),
]
