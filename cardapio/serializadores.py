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
