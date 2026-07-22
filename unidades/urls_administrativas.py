from django.urls import path

from .visoes import ConfiguracaoEntregaAdministrativaView

urlpatterns = [
    path(
        "unidades/<slug:slug_unidade>/configuracao-entrega/",
        ConfiguracaoEntregaAdministrativaView.as_view(),
        name="configuracao-entrega-administrativa",
    )
]
