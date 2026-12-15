import re

from django.conf import settings
from rest_framework import serializers

from pagamentos.models import MetodoPagamento
from pagamentos.pagbank import identificador_pagbank

from .ifood_sob_demanda import link_rastreio_valido
from .models import EstadoEntregaIfood, EstadoPedido, Pedido, TipoEntrega


class ItemDoCheckoutSerializer(serializers.Serializer):
    produto_id = serializers.IntegerField(min_value=1)
    quantidade = serializers.IntegerField(min_value=1, max_value=32767, default=1)
    adicionais_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), default=list, max_length=100
    )
    observacao = serializers.CharField(allow_blank=True, default="", max_length=2000)


class DadosPagamentoSerializer(serializers.Serializer):
    metodo = serializers.ChoiceField(choices=MetodoPagamento.choices)
    cpf = serializers.RegexField(
        r"^(?:[0-9]{11}|[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2})$"
    )
    email = serializers.EmailField(max_length=255)
    cartao_criptografado = serializers.RegexField(
        r"^[A-Za-z0-9+/_=-]+$",
        min_length=128,
        max_length=4096,
        required=False,
        write_only=True,
    )

    def validate_cpf(self, entrada):
        cpf = re.sub(r"[.-]", "", entrada)
        numeros = [int(digito) for digito in cpf]
        for tamanho in (9, 10):
            soma = sum(
                valor * peso
                for valor, peso in zip(
                    numeros[:tamanho],
                    range(tamanho + 1, 1, -1),
                    strict=True,
                )
            )
            if len(set(cpf)) == 1 or (soma * 10) % 11 % 10 != numeros[tamanho]:
                raise serializers.ValidationError("Informe um CPF válido.")
        return cpf

    def validate(self, attrs):
        exige_cartao = attrs["metodo"] == MetodoPagamento.CARTAO_CREDITO
        if exige_cartao != ("cartao_criptografado" in attrs):
            raise serializers.ValidationError(
                "Dados incompatíveis com a forma de pagamento."
            )
        return attrs


class CotacaoCheckoutSerializer(serializers.Serializer):
    slug_unidade = serializers.SlugField()
    tipo_entrega = serializers.ChoiceField(choices=TipoEntrega.choices)
    cliente_telefone = serializers.CharField(
        max_length=32, required=False, allow_blank=True
    )
    endereco = serializers.JSONField(allow_null=True, default=None)
    itens = ItemDoCheckoutSerializer(many=True, allow_empty=False, max_length=200)
    cupom_codigo = serializers.CharField(
        max_length=40, allow_blank=True, required=False
    )


class CheckoutSerializer(CotacaoCheckoutSerializer):
    lembrar_cliente = serializers.BooleanField(required=False)
    endereco_salvo_id = serializers.UUIDField(required=False, allow_null=True)
    chave_checkout = serializers.UUIDField(required=False)
    total_conferido = serializers.DecimalField(
        max_digits=8, decimal_places=2, min_value=0, required=False
    )
    cliente_nome = serializers.CharField(max_length=160)
    cliente_telefone = serializers.CharField(max_length=32)
    observacoes = serializers.CharField(allow_blank=True, default="", max_length=2000)
    dados_pagamento = DadosPagamentoSerializer(required=False, write_only=True)

    def validate(self, attrs):
        tem_dados = "dados_pagamento" in attrs
        if settings.GATEWAY_PIX == "pagbank":
            if (
                not tem_dados
                or "chave_checkout" not in attrs
                or "total_conferido" not in attrs
            ):
                raise serializers.ValidationError(
                    "Confira o total e informe os dados da forma de pagamento."
                )
            if len(attrs["cliente_nome"]) > 120:
                raise serializers.ValidationError(
                    {"cliente_nome": "Use até 120 caracteres."}
                )
        elif tem_dados:
            raise serializers.ValidationError(
                "A forma de pagamento mudou. Atualize a página."
            )
        return attrs


class PagamentoPublicoSerializer(serializers.Serializer):
    estado = serializers.CharField()
    valor = serializers.DecimalField(max_digits=8, decimal_places=2)
    copia_e_cola = serializers.CharField(source="codigo_copia_e_cola")
    expira_em = serializers.DateTimeField()
    metodo = serializers.CharField()
    simulado = serializers.SerializerMethodField()
    pix = serializers.SerializerMethodField()

    def get_simulado(self, pagamento):
        return pagamento.identificador_gateway.startswith("falso-")

    def get_pix(self, pagamento):
        if (
            identificador_pagbank(pagamento.identificador_gateway)
            and pagamento.metodo == MetodoPagamento.PIX
            and pagamento.estado == "pendente"
        ):
            return pagamento.codigo_copia_e_cola
        return ""


class PedidoPublicoSerializer(serializers.ModelSerializer):
    pagamento = PagamentoPublicoSerializer(source="pagamento_atual", read_only=True)
    whatsapp_vinculado = serializers.SerializerMethodField()

    def get_whatsapp_vinculado(self, pedido) -> bool:
        return pedido.contato_whatsapp_id is not None

    def to_representation(self, pedido):
        dados = super().to_representation(pedido)
        if pedido.desconto > 0:
            dados["desconto"] = f"{pedido.desconto:.2f}"
        if pedido.cupom_codigo_snapshot:
            dados["cupom_codigo"] = pedido.cupom_codigo_snapshot
        if pedido.desconto_primeira_compra:
            dados["desconto_primeira_compra"] = True
        entrega = getattr(pedido, "entrega_ifood", None)
        if (
            entrega
            and pedido.estado not in (EstadoPedido.CANCELADO, EstadoPedido.CONCLUIDO)
            and link_rastreio_valido(entrega.link_rastreio)
            and entrega.estado
            in (EstadoEntregaIfood.SOLICITADA, EstadoEntregaIfood.EM_TRANSITO)
        ):
            dados["link_rastreio_ifood"] = entrega.link_rastreio

        return dados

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
