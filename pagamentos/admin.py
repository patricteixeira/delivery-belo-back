from django.contrib import admin

from pedidos.admin import AdministradorSomenteConsulta

from .models import Pagamento


@admin.register(Pagamento)
class PagamentoAdmin(AdministradorSomenteConsulta):
    list_display = ("identificador_gateway", "pedido", "estado", "valor", "aprovado_em")
    list_filter = ("unidade", "estado")
    search_fields = ("identificador_gateway", "pedido__numero")

    def get_queryset(self, request):
        # Consulta administrativa explicitamente autorizada a comparar unidades.
        return Pagamento.objetos.sem_escopo().select_related("pedido", "unidade")
