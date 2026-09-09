from rest_framework import serializers


class EventoPagamentoSerializer(serializers.Serializer):
    identificador_gateway = serializers.CharField(max_length=120)
