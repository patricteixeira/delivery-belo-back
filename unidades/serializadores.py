from rest_framework import serializers

from .models import ModoFrete, Unidade
from .servicos import calcular_aberto_agora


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


class UnidadePublicaResumoSerializer(serializers.ModelSerializer):
    """O que a entrada editorial precisa de cada casa, numa requisição só."""

    aberto_agora = serializers.SerializerMethodField()

    class Meta:
        model = Unidade
        fields = ("nome", "slug", "endereco", "horarios_funcionamento", "aberto_agora")

    def get_aberto_agora(self, unidade: Unidade) -> bool:
        return calcular_aberto_agora(unidade)


class InformacoesPublicasUnidadeSerializer(serializers.ModelSerializer):
    atendimento = AtendimentoPublicoSerializer(source="*", read_only=True)
    frete = FretePublicoSerializer(source="*", read_only=True)
    aberto_agora = serializers.SerializerMethodField()

    class Meta:
        model = Unidade
        fields = (
            "nome",
            "slug",
            "endereco",
            "horarios_funcionamento",
            "aberto_agora",
            "atendimento",
            "frete",
        )

    def get_aberto_agora(self, unidade: Unidade) -> bool:
        return calcular_aberto_agora(unidade)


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
    tempo_estimado_retirada_min = serializers.IntegerField(
        min_value=1,
        max_value=1440,
        required=False,
    )
    tempo_estimado_entrega_min = serializers.IntegerField(
        min_value=1,
        max_value=1440,
        required=False,
    )


class ConfiguracaoProducaoSerializer(serializers.Serializer):
    aceite_automatico = serializers.BooleanField(required=False)
    impressao_automatica = serializers.BooleanField(required=False)


class HorarioFuncionamentoAdministrativoSerializer(serializers.Serializer):
    dia_semana = serializers.IntegerField(min_value=0, max_value=6)
    abre = serializers.CharField()
    fecha = serializers.CharField()


class PerfilPublicoAdministrativoSerializer(serializers.Serializer):
    """Traduz a forma grosseira; a validação profunda é de `servicos.py`."""

    endereco = serializers.JSONField(required=False)
    horarios_funcionamento = HorarioFuncionamentoAdministrativoSerializer(
        many=True,
        required=False,
    )
