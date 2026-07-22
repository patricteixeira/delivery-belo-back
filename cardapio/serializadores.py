from rest_framework import serializers

from unidades.models import Unidade

from .models import Adicional, Categoria, GrupoAdicional, Produto


class UnidadePublicaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Unidade
        fields = ("nome", "slug")


class ProdutoResumoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Produto
        fields = ("id", "nome", "descricao", "preco", "chave_foto", "ordem")


class CategoriaPublicaSerializer(serializers.ModelSerializer):
    produtos = ProdutoResumoSerializer(
        many=True,
        read_only=True,
        source="produtos_publicos",
    )

    class Meta:
        model = Categoria
        fields = ("id", "nome", "ordem", "produtos")


class CategoriaResumoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Categoria
        fields = ("id", "nome")


class AdicionalPublicoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Adicional
        fields = ("id", "nome", "acrescimo_preco")


class GrupoAdicionalPublicoSerializer(serializers.ModelSerializer):
    adicionais = AdicionalPublicoSerializer(
        many=True,
        read_only=True,
        source="adicionais_publicos",
    )

    class Meta:
        model = GrupoAdicional
        fields = (
            "id",
            "nome",
            "minimo_selecoes",
            "maximo_selecoes",
            "adicionais",
        )


class ProdutoPublicoSerializer(serializers.ModelSerializer):
    categoria = CategoriaResumoSerializer(read_only=True)
    grupos_adicionais = GrupoAdicionalPublicoSerializer(
        many=True,
        read_only=True,
        source="grupos_publicos",
    )

    class Meta:
        model = Produto
        fields = (
            "id",
            "nome",
            "descricao",
            "preco",
            "chave_foto",
            "categoria",
            "grupos_adicionais",
        )


class CategoriaAdministrativaSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    nome = serializers.CharField(max_length=100)
    ordem = serializers.IntegerField(min_value=0, default=0)
    ativo = serializers.BooleanField(default=True)


class ProdutoAdministrativoSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    categoria_id = serializers.IntegerField(min_value=1)
    nome = serializers.CharField(max_length=140)
    descricao = serializers.CharField(
        allow_blank=True,
        required=False,
        default="",
    )
    preco = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        min_value=0,
    )
    chave_foto = serializers.CharField(
        max_length=240,
        allow_blank=True,
        required=False,
        default="",
    )
    ordem = serializers.IntegerField(min_value=0, required=False, default=0)
    ativo = serializers.BooleanField(required=False, default=True)
    disponivel = serializers.BooleanField(required=False, default=True)


class GrupoAdicionalAdministrativoSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    produto_id = serializers.IntegerField(min_value=1)
    nome = serializers.CharField(max_length=100)
    minimo_selecoes = serializers.IntegerField(min_value=0, required=False, default=0)
    maximo_selecoes = serializers.IntegerField(min_value=1)


class AdicionalAdministrativoSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    grupo_id = serializers.IntegerField(min_value=1)
    nome = serializers.CharField(max_length=100)
    acrescimo_preco = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        min_value=0,
    )
    disponivel = serializers.BooleanField(required=False, default=True)


class AdicionalNoCardapioAdministrativoSerializer(AdicionalAdministrativoSerializer):
    pass


class GrupoNoCardapioAdministrativoSerializer(GrupoAdicionalAdministrativoSerializer):
    adicionais = AdicionalNoCardapioAdministrativoSerializer(
        many=True,
        read_only=True,
        source="adicionais_administrativos",
    )


class ProdutoNoCardapioAdministrativoSerializer(ProdutoAdministrativoSerializer):
    grupos_adicionais = GrupoNoCardapioAdministrativoSerializer(
        many=True,
        read_only=True,
        source="grupos_adicionais_administrativos",
    )


class CategoriaNoCardapioAdministrativoSerializer(CategoriaAdministrativaSerializer):
    produtos = ProdutoNoCardapioAdministrativoSerializer(
        many=True,
        read_only=True,
        source="produtos_administrativos",
    )


class UnidadeCardapioAdministrativoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Unidade
        fields = ("id", "nome", "slug")
