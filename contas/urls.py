from django.urls import path

from .visoes import ConsultarSessaoView, EntrarView, PrepararCsrfView, SairView

urlpatterns = [
    path("csrf/", PrepararCsrfView.as_view(), name="preparar-csrf"),
    path("entrar/", EntrarView.as_view(), name="entrar"),
    path("sessao/", ConsultarSessaoView.as_view(), name="consultar-sessao"),
    path("sair/", SairView.as_view(), name="sair"),
]
