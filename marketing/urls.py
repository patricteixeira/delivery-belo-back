from django.urls import path

from .artes import arte_publica
from .historico import ClientesView
from .visitas import VisitasView
from .visoes import ArtesView, PreviaView, RascunhosView, RemetenteView

base = "administracao/unidades/<slug:slug_unidade>/marketing/"

urlpatterns = [
    path(base + "clientes/", ClientesView.as_view()),
    path("unidades/<slug:slug_unidade>/marketing/visitas/", VisitasView.as_view()),
    path(base + "artes/", ArtesView.as_view()),
    path(base + "remetente/", RemetenteView.as_view()),
    path(base + "previa/", PreviaView.as_view()),
    path(base + "rascunhos/", RascunhosView.as_view()),
    path(base + "rascunhos/<int:chave>/", RascunhosView.as_view()),
    path("unidades/<slug:slug_unidade>/marketing/artes/<uuid:arte>/", arte_publica),
]
