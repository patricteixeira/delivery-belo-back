from django.urls import path

from .views import informar_saude

urlpatterns = [
    path("api/saude/", informar_saude, name="saude"),
]
