from rest_framework import serializers

from unidades.models import Unidade
from unidades.servicos import PerfilPublicoInvalido, normalizar_horarios_semanais

from .models import Adicional, Categoria, GrupoAdicional, Produto
from .servicos import preco_minimo_publico


class DisponibilidadeProdutoSerializer(serializers.Serializer):
    disponivel = serializers.BooleanField()

    def to_internal_value(self, data):
        if not isinstance(data, dict) or set(data) != {"disponivel"}:
            raise serializers.ValidationError(
                {"disponivel": ["Informe somente a disponibilidade."]}
            )
        return super().to_internal_value(data)


class FotoProdutoSerializer(serializers.Serializer):
    foto = serializers.FileField()
    chave_foto_atual = serializers.CharField(allow_blank=True, max_length=240)


class DuplicarProdutoSerializer(serializers.Serializer):
    nome = serializers.CharField(max_length=140)
    categoria_id = serializers.IntegerField(min_value=1)
    como_combo = serializers.BooleanField(default=False)


class RemocaoFotoProdutoSerializer(serializers.Serializer):
    chave_foto_atual = serializers.CharField(allow_blank=True, max_length=240)


class UnidadePublicaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Unidade
        fields = ("nome", "slug")


class ProdutoResumoSerializer(serializers.ModelSerializer):
    preco_minimo = serializers.SerializerMethodField()

    def get_fields(self):
        campos = super().get_fields()
        if self.context.get("incluir_opcoes"):
            campos["grupos_adicionais"] = GrupoAdicionalPublicoSerializer(
                many=True, read_only=True, source="grupos_publicos"
            )
        return campos

    def get_preco_minimo(self, produto):
        valor = preco_minimo_publico(produto)
        return f"{valor:.2f}" if valor is not None else None

    def to_representation(self, produto):
        dados = super().to_representation(produto)
        if produto.eh_combo:
            dados["eh_combo"] = True
            componentes = {}
            for grupo in getattr(produto, "grupos_publicos", ()):
                for opcao in grupo.adicionais_publicos:
                    prato = opcao.produto_componente
                    if prato is not None:
                        componentes[prato.id] = {
                            "id": prato.id,
                            "nome": prato.nome,
                            "chave_foto": prato.chave_foto,
                        }
            if componentes:
                dados["itens_combo"] = list(componentes.values())
        if produto.percentual_desconto_combo is not None:
            dados["percentual_desconto_combo"] = produto.percentual_desconto_combo
        if produto.selos:
            dados["selos"] = produto.selos
        vigente = getattr(produto, "preco_vigente", produto.preco)
        if vigente != produto.preco:
            dados["preco_regular"] = dados["preco"]
            dados["preco"] = f"{vigente:.2f}"
        return dados

    class Meta:
        model = Produto
        fields = (
            "id",
            "nome",
            "descricao",
            "preco",
            "chave_foto",
            "ordem",
            "preco_minimo",
            "venda_avulsa",
            "informacoes",
        )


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
    nome = serializers.CharField(source="nome_exibido", read_only=True)

    def to_representation(self, opcao):
        dados = super().to_representation(opcao)
        if opcao.preco_avulso is not None:
            dados["preco_avulso"] = f"{opcao.preco_avulso:.2f}"
        if opcao.produto_componente_id and opcao.produto_componente.chave_foto:
            dados["chave_foto"] = opcao.produto_componente.chave_foto
        return dados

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


class AdicionalSemPrecoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Adicional
        fields = ("id", "nome")


class GrupoComPrecoPendenteSerializer(serializers.ModelSerializer):
    adicionais = AdicionalSemPrecoSerializer(
        many=True, read_only=True, source="adicionais_sem_preco"
    )

    class Meta:
        model = GrupoAdicional
        fields = ("id", "nome", "adicionais")


class ProdutoPublicoSerializer(ProdutoResumoSerializer):
    categoria = CategoriaResumoSerializer(read_only=True)
    grupos_adicionais = GrupoAdicionalPublicoSerializer(
        many=True,
        read_only=True,
        source="grupos_publicos",
    )
    grupos_com_preco_pendente = GrupoComPrecoPendenteSerializer(
        many=True, read_only=True
    )

    def to_representation(self, produto):
        dados = super().to_representation(produto)
        if not dados.get("grupos_com_preco_pendente"):
            dados.pop("grupos_com_preco_pendente", None)
        return dados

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
            "grupos_com_preco_pendente",
            "preco_minimo",
            "venda_avulsa",
            "informacoes",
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
    eh_combo = serializers.BooleanField(required=False)
    produtos_combo_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        max_length=100,
        allow_empty=False,
        required=False,
        write_only=True,
    )
    percentual_desconto_combo = serializers.IntegerField(
        min_value=1, max_value=99, allow_null=True, required=False
    )
    selos = serializers.ListField(
        child=serializers.CharField(max_length=36), max_length=8, required=False
    )
    horarios_disponibilidade = serializers.ListField(
        child=serializers.DictField(), max_length=7, required=False
    )
    preco_promocional = serializers.DecimalField(
        max_digits=8, decimal_places=2, min_value=0, allow_null=True, required=False
    )
    horarios_promocao = serializers.ListField(
        child=serializers.DictField(), max_length=7, required=False
    )

    def validate_selos(self, selos):
        if len({selo.casefold() for selo in selos}) != len(selos):
            raise serializers.ValidationError("Informe cada selo uma única vez.")
        return selos

    def validate_horarios_disponibilidade(self, horarios):
        try:
            return normalizar_horarios_semanais(horarios)
        except PerfilPublicoInvalido as erro:
            raise serializers.ValidationError(str(erro)) from erro

    validate_horarios_promocao = validate_horarios_disponibilidade

    def to_representation(self, produto):
        dados = super().to_representation(produto)
        for campo in (
            "eh_combo",
            "selos",
            "horarios_disponibilidade",
            "horarios_promocao",
        ):
            if not dados[campo]:
                dados.pop(campo)
        if dados["preco_promocional"] is None:
            dados.pop("preco_promocional")
        if dados["percentual_desconto_combo"] is None:
            dados.pop("percentual_desconto_combo")
        return dados


class GrupoAdicionalAdministrativoSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    produto_id = serializers.IntegerField(min_value=1, allow_null=True)
    nome = serializers.CharField(max_length=100)
    minimo_selecoes = serializers.IntegerField(min_value=0, required=False, default=0)
    maximo_selecoes = serializers.IntegerField(min_value=1)
    ordem = serializers.IntegerField(min_value=0, max_value=32767, required=False)

    def to_representation(self, grupo):
        dados = super().to_representation(grupo)
        if not dados["ordem"]:
            dados.pop("ordem")
        return dados


class ReplicarGrupoAdicionalSerializer(serializers.Serializer):
    produtos_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=300
    )


class AdicionalAdministrativoSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    grupo_id = serializers.IntegerField(min_value=1)
    nome = serializers.CharField(max_length=100, required=False)
    acrescimo_preco = serializers.DecimalField(
        max_digits=8,
        decimal_places=2,
        min_value=0,
        required=False,
    )
    disponivel = serializers.BooleanField(required=False, default=True)
    produto_componente_id = serializers.IntegerField(
        min_value=1, allow_null=True, required=False
    )

    def to_representation(self, adicional):
        dados = super().to_representation(adicional)
        dados["nome"] = adicional.nome_exibido
        if dados["produto_componente_id"] is None:
            dados.pop("produto_componente_id")
        return dados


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
