from django.contrib import admin
from django.urls import include, path, re_path

from auditoria.visoes import AuditoriaAdministrativaView
from cardapio.visoes import (
    detalhar_produto_publico,
    listar_cardapio_publico,
    servir_foto_publica,
)
from clientes.visoes import (
    ClienteLembradoView,
    EntradaClienteView,
    LinkClienteAdministrativoView,
)
from marketing.visoes import NovidadesView, PainelMarketingView
from mensagens.visoes import (
    SimuladorWhatsappView,
    VinculoWhatsappView,
    WebhookWhatsappView,
)
from pagamentos.visoes import WebhookPagamentoView
from pedidos.visoes_publicas import AcompanhamentoPublicoView, SimulacaoPagamentoView
from unidades.visoes import (
    detalhar_informacoes_publicas_unidade,
    listar_unidades_publicas,
)

from .visoes import informar_saude

urlpatterns = [
    path("api/", include("marketing.urls")),
    path("api/unidades/<slug:slug_unidade>/marketing/", NovidadesView.as_view()),
    path(
        "api/unidades/<slug:slug_unidade>/marketing/confirmar/",
        NovidadesView.as_view(),
        {"acao": "confirmar"},
    ),
    path(
        "api/unidades/<slug:slug_unidade>/marketing/sair/",
        NovidadesView.as_view(),
        {"acao": "sair"},
    ),
    path(
        "api/administracao/unidades/<slug:slug_unidade>/marketing/",
        PainelMarketingView.as_view(),
    ),
    path(
        "api/administracao/unidades/<slug:slug_unidade>/marketing/<int:campanha_id>/encerrar/",
        PainelMarketingView.as_view(),
    ),
    path(
        "api/administracao/unidades/<slug:slug_unidade>/auditoria/",
        AuditoriaAdministrativaView.as_view(),
    ),
    path(
        "api/administracao/unidades/<slug:slug_unidade>/whatsapp-simulado/mensagens/",
        SimuladorWhatsappView.as_view(),
        name="simulador-whatsapp",
    ),
    path("api/unidades/<slug:slug_unidade>/cliente/", ClienteLembradoView.as_view()),
    path(
        "api/unidades/<slug:slug_unidade>/cliente/entrar/", EntradaClienteView.as_view()
    ),
    path(
        "api/administracao/unidades/<slug:slug_unidade>/pedidos/<int:pedido_id>/link-cliente/",
        LinkClienteAdministrativoView.as_view(),
    ),
    path(
        "api/unidades/<slug:slug_unidade>/pedidos/<str:codigo_publico>/simular-pagamento/",
        SimulacaoPagamentoView.as_view(),
        name="simulacao-pagamento-homologacao",
    ),
    path(
        "api/unidades/<slug:slug_unidade>/pedidos/<str:codigo_publico>/whatsapp/",
        VinculoWhatsappView.as_view(),
        name="vinculo-whatsapp",
    ),
    path(
        "api/unidades/<slug:slug_unidade>/pedidos/<str:codigo_publico>/",
        AcompanhamentoPublicoView.as_view(),
        name="acompanhamento-publico-por-unidade",
    ),
    re_path(
        r"^api/unidades/(?P<slug_unidade>[-a-zA-Z0-9_]+)/fotos/(?P<identificador>[a-f0-9]{32})\.webp$",
        servir_foto_publica,
        name="foto-produto-publica",
    ),
    path("admin/", admin.site.urls),
    path("api/saude/", informar_saude, name="saude"),
    path(
        "api/webhooks/pagamentos/",
        WebhookPagamentoView.as_view(),
        name="webhook-pagamentos",
    ),
    path(
        "api/webhooks/whatsapp/",
        WebhookWhatsappView.as_view(),
        name="webhook-whatsapp",
    ),
    path("api/autenticacao/", include("contas.urls")),
    path("api/pedidos/", include("pedidos.urls_publicas")),
    path("api/administracao/", include("unidades.urls_administrativas")),
    path("api/administracao/", include("cardapio.urls_administrativas")),
    path("api/administracao/", include("pedidos.urls")),
    path("api/administracao/", include("financeiro.urls")),
    path(
        "api/unidades/",
        listar_unidades_publicas,
        name="unidades-publicas",
    ),
    path(
        "api/unidades/<slug:slug_unidade>/informacoes/",
        detalhar_informacoes_publicas_unidade,
        name="informacoes-publicas-unidade",
    ),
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
