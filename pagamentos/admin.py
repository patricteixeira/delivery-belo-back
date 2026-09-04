from django.contrib import admin

from .models import Pagamento


@admin.register(Pagamento)
class PagamentoAdmin(admin.ModelAdmin):
    list_display = ("identificador_gateway", "pedido", "estado", "valor", "aprovado_em")
    list_filter = ("unidade", "estado")
    search_fields = ("identificador_gateway", "pedido__numero")
