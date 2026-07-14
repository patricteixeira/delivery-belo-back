from django.urls import path

from .visoes import EstadoPedidoAdministrativoView, FilaPedidosAdministrativaView

urlpatterns = [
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
