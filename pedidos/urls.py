from django.urls import path

from .visoes import (
    AceitePedidoAdministrativoView,
    AjusteItemPedidoView,
    DesfazerTransicaoView,
    DetalhePedidoHistoricoView,
    EstadoPedidoAdministrativoView,
    FilaPedidosAdministrativaView,
    HistoricoPedidosAdministrativoView,
)
from .visoes_ifood import EntregaIfoodView
from .visoes_impressao import (
    EnvioImpressaoView,
    ReenvioComandaView,
    RegistroDisparoImpressaoView,
    ReservaImpressaoView,
)

urlpatterns = [
    path(
        "unidades/<slug:slug_unidade>/pedidos/<int:pedido_id>/entrega-ifood/",
        EntregaIfoodView.as_view(),
    ),
    path(
        "unidades/<slug:slug_unidade>/pedidos/<int:pedido_id>/itens/<int:item_id>/ajustar/",
        AjusteItemPedidoView.as_view(),
    ),
    path(
        "unidades/<slug:slug_unidade>/pedidos/<int:pedido_id>/reenviar-comanda/",
        ReenvioComandaView.as_view(),
    ),
    path(
        "unidades/<slug:slug_unidade>/pedidos/<int:pedido_id>/aceitar/",
        AceitePedidoAdministrativoView.as_view(),
    ),
    path(
        "unidades/<slug:slug_unidade>/impressao/<int:comanda_id>/registrar-disparo/",
        RegistroDisparoImpressaoView.as_view(),
    ),
    path(
        "unidades/<slug:slug_unidade>/impressao/reservar/",
        ReservaImpressaoView.as_view(),
    ),
    path(
        "unidades/<slug:slug_unidade>/impressao/<int:comanda_id>/enviar/",
        EnvioImpressaoView.as_view(),
    ),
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
    path(
        "unidades/<slug:slug_unidade>/pedidos/<int:pedido_id>/desfazer-transicao/",
        DesfazerTransicaoView.as_view(),
        name="desfazer-transicao-pedido",
    ),
]
