from rest_framework import serializers

from .models import Unidade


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


class InformacoesPublicasUnidadeSerializer(serializers.ModelSerializer):
    atendimento = AtendimentoPublicoSerializer(source="*", read_only=True)
    frete = FretePublicoSerializer(source="*", read_only=True)

    class Meta:
        model = Unidade
        fields = ("nome", "slug", "atendimento", "frete")
