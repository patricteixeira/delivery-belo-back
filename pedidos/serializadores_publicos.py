from rest_framework import serializers

from .models import Pedido, TipoEntrega


class ItemDoCheckoutSerializer(serializers.Serializer):
    produto_id = serializers.IntegerField(min_value=1)
    quantidade = serializers.IntegerField(min_value=1, max_value=32767, default=1)
    adicionais_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), default=list, max_length=100
    )
    observacao = serializers.CharField(allow_blank=True, default="", max_length=2000)


class CheckoutSerializer(serializers.Serializer):
    lembrar_cliente = serializers.BooleanField(required=False)
    chave_checkout = serializers.UUIDField(required=False)
    total_conferido = serializers.DecimalField(
        max_digits=8, decimal_places=2, min_value=0, required=False
    )
    slug_unidade = serializers.SlugField()
    tipo_entrega = serializers.ChoiceField(choices=TipoEntrega.choices)
    cliente_nome = serializers.CharField(max_length=160)
    cliente_telefone = serializers.CharField(max_length=32)
    endereco = serializers.JSONField(allow_null=True, default=None)
    observacoes = serializers.CharField(allow_blank=True, default="", max_length=2000)
    itens = ItemDoCheckoutSerializer(many=True, allow_empty=False, max_length=200)


class PagamentoPublicoSerializer(serializers.Serializer):
    estado = serializers.CharField()
    valor = serializers.DecimalField(max_digits=8, decimal_places=2)
    copia_e_cola = serializers.CharField(source="codigo_copia_e_cola")
    expira_em = serializers.DateTimeField()


class PedidoPublicoSerializer(serializers.ModelSerializer):
    pagamento = PagamentoPublicoSerializer(source="pagamento_atual", read_only=True)
    whatsapp_vinculado = serializers.SerializerMethodField()

    def get_whatsapp_vinculado(self, pedido) -> bool:
        return pedido.contato_whatsapp_id is not None

    class Meta:
        model = Pedido
        fields = (
            "codigo_publico",
            "numero",
            "estado",
            "tipo_entrega",
            "subtotal",
            "taxa_entrega",
            "total",
            "tempo_estimado_min",
            "pagamento",
            "whatsapp_vinculado",
        )
