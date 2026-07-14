from django.contrib import admin
from django.urls import path

from .views import informar_saude

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/saude/", informar_saude, name="saude"),
]
