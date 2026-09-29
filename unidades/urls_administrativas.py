from django.urls import path

from .visoes import (
    ConfiguracaoEntregaAdministrativaView,
    ConfiguracaoProducaoView,
    PerfilPublicoAdministrativoView,
)

urlpatterns = [
    path(
        "unidades/<slug:slug_unidade>/configuracao-producao/",
        ConfiguracaoProducaoView.as_view(),
    ),
    path(
        "unidades/<slug:slug_unidade>/configuracao-entrega/",
        ConfiguracaoEntregaAdministrativaView.as_view(),
        name="configuracao-entrega-administrativa",
    ),
    path(
        "unidades/<slug:slug_unidade>/perfil-publico/",
        PerfilPublicoAdministrativoView.as_view(),
        name="perfil-publico-administrativo",
    ),
]
