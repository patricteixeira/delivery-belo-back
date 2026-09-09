from django.urls import path

from .visoes import ComparativoFinanceiroView, FinanceiroUnidadeView

urlpatterns = [
    path(
        "unidades/<slug:slug_unidade>/relatorios/financeiro/",
        FinanceiroUnidadeView.as_view(),
        name="financeiro-unidade",
    ),
    path(
        "relatorios/financeiro/comparativo/",
        ComparativoFinanceiroView.as_view(),
        name="financeiro-comparativo",
    ),
]
