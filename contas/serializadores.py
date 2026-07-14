from rest_framework import serializers


class CredenciaisEntradaSerializer(serializers.Serializer):
    identificador = serializers.CharField(
        max_length=150,
        allow_blank=False,
        trim_whitespace=True,
    )
    senha = serializers.CharField(
        max_length=128,
        allow_blank=False,
        trim_whitespace=False,
        write_only=True,
        style={"input_type": "password"},
    )


class UsuarioSessaoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    nome_usuario = serializers.CharField()
    nome_completo = serializers.CharField()
    email = serializers.EmailField(allow_blank=True)


class UnidadeSessaoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    nome = serializers.CharField()
    slug = serializers.SlugField()
    papel = serializers.CharField()


class ContextoSessaoSerializer(serializers.Serializer):
    usuario = UsuarioSessaoSerializer()
    unidades = UnidadeSessaoSerializer(many=True)
