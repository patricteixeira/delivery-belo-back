from rest_framework import serializers

from unidades.models import Unidade

from .models import AdicionalItemPedido, EstadoPedido, ItemPedido, Pedido

ESTADOS_ACEITOS_NO_FILTRO_DA_FILA = (
    EstadoPedido.CRIADO,
    EstadoPedido.CONFIRMADO,
    EstadoPedido.EM_PREPARO,
    EstadoPedido.PRONTO,
)


class UnidadeAdministrativaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Unidade
        fields = ("id", "nome", "slug")


class ClientePedidoSerializer(serializers.Serializer):
    nome = serializers.CharField(source="cliente_nome", read_only=True)
    telefone = serializers.CharField(source="cliente_telefone", read_only=True)


class ValoresPedidoSerializer(serializers.Serializer):
    subtotal = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )
    desconto = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )
    taxa_entrega = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )
    total = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )


class AdicionalItemPedidoSerializer(serializers.ModelSerializer):
    nome = serializers.CharField(source="nome_snapshot", read_only=True)
    acrescimo_preco = serializers.DecimalField(
        source="acrescimo_preco_snapshot",
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = AdicionalItemPedido
        fields = ("id", "nome", "acrescimo_preco")


class ItemPedidoAdministrativoSerializer(serializers.ModelSerializer):
    nome = serializers.CharField(source="nome_snapshot", read_only=True)
    preco_unitario = serializers.DecimalField(
        source="preco_unitario_snapshot",
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )
    adicionais = AdicionalItemPedidoSerializer(many=True, read_only=True)

    class Meta:
        model = ItemPedido
        fields = (
            "id",
            "nome",
            "preco_unitario",
            "quantidade",
            "observacao",
            "adicionais",
        )


class PedidoAdministrativoSerializer(serializers.ModelSerializer):
    cliente = ClientePedidoSerializer(source="*", read_only=True)
    valores = ValoresPedidoSerializer(source="*", read_only=True)
    itens = ItemPedidoAdministrativoSerializer(many=True, read_only=True)

    class Meta:
        model = Pedido
        fields = (
            "id",
            "numero",
            "estado",
            "tipo_entrega",
            "cliente",
            "endereco",
            "observacoes",
            "valores",
            "tempo_estimado_min",
            "itens",
            "criado_em",
            "atualizado_em",
        )


class FiltroFilaPedidosSerializer(serializers.Serializer):
    estado = serializers.ChoiceField(
        choices=tuple(
            (estado, estado.label) for estado in ESTADOS_ACEITOS_NO_FILTRO_DA_FILA
        ),
        required=False,
    )


class AlteracaoEstadoPedidoSerializer(serializers.Serializer):
    estado = serializers.ChoiceField(choices=EstadoPedido.choices)
    motivo = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
    )
