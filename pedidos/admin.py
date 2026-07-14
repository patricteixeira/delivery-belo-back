from django.contrib import admin

from .models import (
    AdicionalItemPedido,
    EventoPedido,
    ItemPedido,
    Pedido,
    SequenciaPedido,
)


class AdministradorSomenteConsulta(admin.ModelAdmin):
    """Impede alterações manuais em registros que formam o histórico do pedido."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Pedido)
class PedidoAdmin(AdministradorSomenteConsulta):
    list_display = [
        "numero",
        "unidade",
        "estado",
        "tipo_entrega",
        "cliente_nome",
        "total",
        "criado_em",
    ]
    list_filter = ["unidade", "estado", "tipo_entrega", "data_operacional"]
    search_fields = ["numero", "codigo_publico", "cliente_nome", "cliente_telefone"]
    ordering = ["-criado_em"]

    def get_queryset(self, request):
        # A visão administrativa é autorizada a comparar pedidos entre unidades.
        return Pedido.objetos.sem_escopo().select_related("unidade")


@admin.register(ItemPedido)
class ItemPedidoAdmin(AdministradorSomenteConsulta):
    list_display = [
        "pedido",
        "nome_snapshot",
        "quantidade",
        "preco_unitario_snapshot",
    ]
    search_fields = ["pedido__numero", "nome_snapshot"]
    list_select_related = ["pedido"]


@admin.register(AdicionalItemPedido)
class AdicionalItemPedidoAdmin(AdministradorSomenteConsulta):
    list_display = ["item", "nome_snapshot", "acrescimo_preco_snapshot"]
    search_fields = ["item__pedido__numero", "nome_snapshot"]
    list_select_related = ["item", "item__pedido"]


@admin.register(EventoPedido)
class EventoPedidoAdmin(AdministradorSomenteConsulta):
    list_display = ["pedido", "tipo", "de_estado", "para_estado", "criado_em"]
    list_filter = ["tipo", "de_estado", "para_estado"]
    search_fields = ["pedido__numero", "tipo"]
    list_select_related = ["pedido"]
    ordering = ["-criado_em"]


@admin.register(SequenciaPedido)
class SequenciaPedidoAdmin(AdministradorSomenteConsulta):
    list_display = ["unidade", "data", "ultimo_numero"]
    list_filter = ["unidade", "data"]
    list_select_related = ["unidade"]
    ordering = ["-data", "unidade"]
