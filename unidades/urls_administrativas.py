from django.urls import path

from .visoes import (
    ConfiguracaoEntregaAdministrativaView,
    ConfiguracaoProducaoView,
    CupomPrimeiraCompraView,
    CupomPromocionalView,
    PausaCardapioView,
    PerfilPublicoAdministrativoView,
)

urlpatterns = [
    path("unidades/<slug:slug_unidade>/pausa-cardapio/", PausaCardapioView.as_view()),
    path("unidades/<slug:slug_unidade>/cupons/", CupomPromocionalView.as_view()),
    path(
        "unidades/<slug:slug_unidade>/cupons/<int:cupom_id>/",
        CupomPromocionalView.as_view(http_method_names=["patch", "options"]),
    ),
    path(
        "unidades/<slug:slug_unidade>/cupom-primeira-compra/",
        CupomPrimeiraCompraView.as_view(),
        name="cupom-primeira-compra",
    ),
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
