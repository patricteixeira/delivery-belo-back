from django.urls import path

from .visoes import (
    ConfiguracaoEntregaAdministrativaView,
    PerfilPublicoAdministrativoView,
)

urlpatterns = [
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
