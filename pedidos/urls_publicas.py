from django.urls import path

from .visoes_publicas import (
    AcompanhamentoPublicoView,
    CheckoutPublicoView,
    PagamentoPublicoView,
)

urlpatterns = [
    path("", CheckoutPublicoView.as_view(), name="checkout-publico"),
    path(
        "<str:codigo_publico>/",
        AcompanhamentoPublicoView.as_view(),
        name="acompanhamento-publico",
    ),
    path(
        "<str:codigo_publico>/pagamentos/",
        PagamentoPublicoView.as_view(),
        name="pagamento-publico",
    ),
]
