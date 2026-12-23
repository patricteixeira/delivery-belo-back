from decimal import Decimal

from django.conf import settings
from rest_framework import serializers

from marketing.models import Campanha

from .models import CupomPromocional, ModoFrete, Unidade
from .servicos import EstadoCardapio, calcular_estado_cardapio


class AtendimentoPublicoSerializer(serializers.Serializer):
    aceita_retirada = serializers.BooleanField(read_only=True)
    aceita_entrega = serializers.BooleanField(read_only=True)
    tempo_estimado_retirada_min = serializers.IntegerField(read_only=True)
    tempo_estimado_entrega_min = serializers.IntegerField(read_only=True)


class FretePublicoSerializer(serializers.Serializer):
    modo = serializers.CharField(source="modo_frete", read_only=True)
    valor = serializers.DecimalField(
        source="valor_frete",
        max_digits=8,
        decimal_places=2,
        read_only=True,
    )
    faixas = serializers.JSONField(source="faixas_frete", read_only=True)

    def to_representation(self, unidade):
        dados = super().to_representation(unidade)
        if (
            unidade.modo_frete == ModoFrete.POR_DISTANCIA
            and not unidade.frete_gratis_distancia
            and unidade.frete_gratis_condicionado
        ):
            dados["frete_gratis_condicionado"] = unidade.frete_gratis_condicionado
        return dados


class UnidadePublicaResumoSerializer(serializers.ModelSerializer):
    """O que a entrada editorial precisa de cada casa, numa requisição só."""

    class Meta:
        model = Unidade
        fields = ("nome", "slug", "endereco", "horarios_funcionamento")

    def to_representation(self, unidade):
        dados = super().to_representation(unidade)
        if unidade.horarios_especiais:
            dados["horarios_especiais"] = unidade.horarios_especiais
        estado = calcular_estado_cardapio(unidade)
        dados["estado_cardapio"] = estado
        dados["aberto_agora"] = estado == EstadoCardapio.ABERTO
        return dados


class InformacoesPublicasUnidadeSerializer(UnidadePublicaResumoSerializer):
    atendimento = AtendimentoPublicoSerializer(source="*", read_only=True)
    frete = FretePublicoSerializer(source="*", read_only=True)
    pagamento = serializers.SerializerMethodField()

    class Meta(UnidadePublicaResumoSerializer.Meta):
        fields = (
            *UnidadePublicaResumoSerializer.Meta.fields,
            "atendimento",
            "frete",
            "pagamento",
        )

    def get_fields(self):
        campos = super().get_fields()
        if settings.GATEWAY_PIX != "pagbank":
            campos.pop("pagamento")
        return campos

    def get_pagamento(self, unidade: Unidade):
        return {
            "provedor": "pagbank",
            "chave_publica_cartao": settings.PAGBANK_CHAVE_PUBLICA_CARTAO,
            "sandbox": settings.PAGBANK_AMBIENTE == "sandbox",
        }

    def to_representation(self, unidade):
        dados = super().to_representation(unidade)
        if unidade.codigo_cupom_primeira_compra:
            dados["cupom_primeira_compra_disponivel"] = True
        if unidade.desconto_primeira_compra_automatico:
            dados["desconto_primeira_compra_automatico"] = True
        if CupomPromocional.objetos.por_unidade(unidade).filter(
            ativo=True
        ).exists() or (
            Campanha.objetos.por_unidade(unidade)
            .filter(ativa=True)
            .exclude(percentual=None, frete_gratis=False)
            .exists()
        ):
            dados["cupom_promocional_disponivel"] = True
        return dados


class PausaCardapioSerializer(serializers.Serializer):
    cardapio_pausado = serializers.BooleanField()
    estado_cardapio = serializers.SerializerMethodField()

    def get_estado_cardapio(self, unidade: Unidade) -> EstadoCardapio:
        return calcular_estado_cardapio(unidade)


class FaixaFreteAdministrativaSerializer(serializers.Serializer):
    ate_subtotal = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        min_value=0,
    )
    valor = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        min_value=0,
    )


class FaixaDistanciaSerializer(serializers.Serializer):
    ate_km = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0.01")
    )
    valor = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=0)
    tempo_minutos = serializers.IntegerField(min_value=1, max_value=1440)


class FreteGratisCondicionadoSerializer(serializers.Serializer):
    ate_km = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0.01")
    )
    acima_subtotal = serializers.DecimalField(
        max_digits=8, decimal_places=2, min_value=0
    )


class ConfiguracaoEntregaAdministrativaSerializer(serializers.Serializer):
    aceita_retirada = serializers.BooleanField(required=False)
    aceita_entrega = serializers.BooleanField(required=False)
    modo_frete = serializers.ChoiceField(choices=ModoFrete.choices, required=False)
    valor_frete = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        min_value=0,
        required=False,
    )
    faixas_frete = FaixaFreteAdministrativaSerializer(many=True, required=False)
    faixas_distancia = FaixaDistanciaSerializer(
        many=True, required=False, max_length=100
    )
    frete_gratis_distancia = serializers.BooleanField(required=False)
    frete_gratis_condicionado = FreteGratisCondicionadoSerializer(
        required=False, allow_null=True
    )
    tempo_estimado_retirada_min = serializers.IntegerField(
        min_value=1, max_value=1440, required=False
    )
    tempo_estimado_entrega_min = serializers.IntegerField(
        min_value=1, max_value=1440, required=False
    )

    def to_representation(self, unidade):
        dados = super().to_representation(unidade)
        if unidade.frete_gratis_condicionado is None:
            dados.pop("frete_gratis_condicionado")
        if (
            not unidade.faixas_distancia
            and unidade.modo_frete != ModoFrete.POR_DISTANCIA
        ):
            dados.pop("faixas_distancia")
            dados.pop("frete_gratis_distancia")
        return dados


class CupomPromocionalSerializer(serializers.ModelSerializer):
    codigo = serializers.RegexField(r"^[A-Za-z0-9_-]+$", max_length=40)
    percentual = serializers.IntegerField(min_value=1, max_value=99, required=False)

    class Meta:
        model = CupomPromocional
        fields = ("id", "codigo", "percentual", "ativo", "frete_gratis")

    def validate(self, dados):
        if dados.get("frete_gratis"):
            if "percentual" in dados:
                raise serializers.ValidationError("Escolha apenas um benefício.")
            dados["percentual"] = None
        elif "percentual" in dados:
            dados["frete_gratis"] = False
        elif not self.instance or (
            self.instance.frete_gratis and dados.get("frete_gratis") is False
        ):
            raise serializers.ValidationError(
                "Informe o percentual ou escolha frete grátis."
            )
        return dados

    def to_representation(self, instance):
        dados = super().to_representation(instance)
        if not instance.frete_gratis:
            dados.pop("frete_gratis")
        return dados

    def validate_codigo(self, codigo):
        return codigo.upper()

    def create(self, dados):
        unidade = dados["unidade"]
        return CupomPromocional.objetos.por_unidade(unidade).create(**dados)

    def update(self, cupom, dados):
        for campo, valor in dados.items():
            setattr(cupom, campo, valor)
        cupom.save(update_fields=[*dados, "atualizado_em"])
        return cupom


class CupomPrimeiraCompraSerializer(serializers.Serializer):
    codigo = serializers.RegexField(
        r"^[A-Za-z0-9_-]+$", max_length=40, allow_blank=True
    )

    def validate_codigo(self, valor):
        return valor.upper()


class ConfiguracaoProducaoSerializer(serializers.Serializer):
    aceite_automatico = serializers.BooleanField(required=False)
    impressao_automatica = serializers.BooleanField(required=False)


class HorarioFuncionamentoAdministrativoSerializer(serializers.Serializer):
    dia_semana = serializers.IntegerField(min_value=0, max_value=6)
    abre = serializers.CharField()
    fecha = serializers.CharField()


class PerfilPublicoAdministrativoSerializer(serializers.Serializer):
    """Traduz a forma grosseira; a validação profunda é de `servicos.py`."""

    horarios_especiais = serializers.JSONField(required=False, write_only=True)

    def to_representation(self, unidade):
        dados = super().to_representation(unidade)
        if unidade.horarios_especiais:
            dados["horarios_especiais"] = unidade.horarios_especiais
        return dados

    endereco = serializers.JSONField(required=False)
    horarios_funcionamento = HorarioFuncionamentoAdministrativoSerializer(
        many=True,
        required=False,
    )
