from django.contrib import admin
from django.urls import path

from cardapio.visoes import detalhar_produto_publico, listar_cardapio_publico

from .visoes import informar_saude

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/saude/", informar_saude, name="saude"),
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
