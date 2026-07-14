from django.contrib import admin

from .models import Unidade, VinculoUsuarioUnidade


@admin.register(Unidade)
class UnidadeAdmin(admin.ModelAdmin):
    list_display = [
        "nome",
        "slug",
        "ativo",
        "aceita_retirada",
        "aceita_entrega",
    ]
    list_filter = ["ativo", "aceita_retirada", "aceita_entrega", "modo_frete"]
    search_fields = ["nome", "slug"]
    ordering = ["nome"]


@admin.register(VinculoUsuarioUnidade)
class VinculoUsuarioUnidadeAdmin(admin.ModelAdmin):
    list_display = ["usuario", "unidade", "papel", "ativo"]
    list_filter = ["unidade", "papel", "ativo"]
    search_fields = ["usuario__username", "usuario__email", "unidade__nome"]
