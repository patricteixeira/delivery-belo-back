from django.urls import path

from .visoes import (
    DetalhePedidoHistoricoView,
    EstadoPedidoAdministrativoView,
    FilaPedidosAdministrativaView,
    HistoricoPedidosAdministrativoView,
)

urlpatterns = [
    path(
        "unidades/<slug:slug_unidade>/pedidos/historico/",
        HistoricoPedidosAdministrativoView.as_view(),
        name="historico-pedidos-administrativo",
    ),
    path(
        "unidades/<slug:slug_unidade>/pedidos/historico/<int:pedido_id>/",
        DetalhePedidoHistoricoView.as_view(),
        name="detalhe-pedido-historico",
    ),
    path(
        "unidades/<slug:slug_unidade>/pedidos/",
        FilaPedidosAdministrativaView.as_view(),
        name="fila-pedidos-administrativa",
    ),
    path(
        "unidades/<slug:slug_unidade>/pedidos/<int:pedido_id>/estado/",
        EstadoPedidoAdministrativoView.as_view(),
        name="estado-pedido-administrativo",
    ),
]
