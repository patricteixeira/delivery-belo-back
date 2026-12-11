from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from unidades.escopo import ModeloComEscopoDeUnidade


def _garantir_recurso_da_mesma_unidade(
    *,
    unidade_id: int | None,
    recurso,
    nome_campo: str,
) -> None:
    if unidade_id and recurso and recurso.unidade_id != unidade_id:
        raise ValidationError(
            {nome_campo: "O recurso selecionado pertence a outra unidade."}
        )


class Categoria(ModeloComEscopoDeUnidade):
    nome = models.CharField(max_length=100)
    ordem = models.PositiveSmallIntegerField(default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "nome"]
        constraints = [
            models.UniqueConstraint(
                fields=["unidade", "nome"],
                name="categoria_nome_unico_por_unidade",
            )
        ]
        verbose_name = "categoria"
        verbose_name_plural = "categorias"

    def __str__(self) -> str:
        return self.nome


class Produto(ModeloComEscopoDeUnidade):
    categoria = models.ForeignKey(
        Categoria,
        on_delete=models.PROTECT,
        related_name="produtos",
    )
    nome = models.CharField(max_length=140)
    descricao = models.TextField(blank=True, default="")
    preco = models.DecimalField(max_digits=8, decimal_places=2)
    chave_foto = models.CharField(max_length=240, blank=True, default="")
    foto_personalizada = models.BooleanField(default=False)
    ordem = models.PositiveSmallIntegerField(default=0)
    ativo = models.BooleanField(default=True)
    disponivel = models.BooleanField(default=True)
    eh_combo = models.BooleanField(default=False)
    percentual_desconto_combo = models.PositiveSmallIntegerField(null=True, blank=True)
    selos = models.JSONField(default=list, blank=True)
    horarios_disponibilidade = models.JSONField(default=list, blank=True)
    preco_promocional = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    horarios_promocao = models.JSONField(default=list, blank=True)

    # Itens informativos do menu permanecem visíveis, sem venda independente.
    venda_avulsa = models.BooleanField(default=True)
    informacoes = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["ordem", "nome"]
        constraints = [
            models.CheckConstraint(
                condition=Q(preco__gte=Decimal("0.00")),
                name="produto_preco_nao_negativo",
            ),
            models.CheckConstraint(
                condition=Q(preco_promocional__isnull=True)
                | Q(preco_promocional__gte=0, preco_promocional__lt=F("preco")),
                name="produto_preco_promocional_valido",
            ),
            models.CheckConstraint(
                condition=Q(percentual_desconto_combo__isnull=True)
                | Q(
                    eh_combo=True,
                    preco=0,
                    preco_promocional__isnull=True,
                    percentual_desconto_combo__gte=1,
                    percentual_desconto_combo__lte=99,
                ),
                name="produto_desconto_combo_valido",
            ),
            models.UniqueConstraint(
                fields=["unidade", "categoria", "nome"],
                name="produto_nome_unico_na_categoria",
            ),
        ]
        indexes = [
            models.Index(
                fields=["unidade", "categoria", "ativo", "disponivel", "ordem"],
                name="produto_cardapio_unidade_idx",
            )
        ]
        verbose_name = "produto"
        verbose_name_plural = "produtos"

    def __str__(self) -> str:
        return self.nome

    def clean(self) -> None:
        super().clean()
        _garantir_recurso_da_mesma_unidade(
            unidade_id=self.unidade_id,
            recurso=self.categoria,
            nome_campo="categoria",
        )


class GrupoAdicional(ModeloComEscopoDeUnidade):
    produto = models.ForeignKey(
        Produto,
        on_delete=models.CASCADE,
        related_name="grupos_adicionais",
        null=True,
        blank=True,
    )
    nome = models.CharField(max_length=100)
    minimo_selecoes = models.PositiveSmallIntegerField(default=0)
    maximo_selecoes = models.PositiveSmallIntegerField()
    ordem = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordem", "nome"]
        constraints = [
            models.CheckConstraint(
                condition=Q(maximo_selecoes__gte=1),
                name="grupo_maximo_selecoes_positivo",
            ),
            models.CheckConstraint(
                condition=Q(minimo_selecoes__lte=F("maximo_selecoes")),
                name="grupo_limites_selecao_coerentes",
            ),
            models.UniqueConstraint(
                fields=["unidade", "produto", "nome"],
                name="grupo_nome_unico_no_produto",
            ),
            models.UniqueConstraint(
                fields=["unidade", "nome"],
                condition=Q(produto__isnull=True),
                name="modelo_adicional_nome_unico_na_unidade",
            ),
        ]
        verbose_name = "grupo de adicionais"
        verbose_name_plural = "grupos de adicionais"

    def __str__(self) -> str:
        return self.nome

    def clean(self) -> None:
        super().clean()
        _garantir_recurso_da_mesma_unidade(
            unidade_id=self.unidade_id,
            recurso=self.produto,
            nome_campo="produto",
        )


class Adicional(ModeloComEscopoDeUnidade):
    grupo = models.ForeignKey(
        GrupoAdicional,
        on_delete=models.CASCADE,
        related_name="adicionais",
    )
    nome = models.CharField(max_length=140)
    acrescimo_preco = models.DecimalField(max_digits=8, decimal_places=2)
    disponivel = models.BooleanField(default=True)
    exige_preco = models.BooleanField(default=False, db_default=False)
    produto_componente = models.ForeignKey(
        Produto,
        on_delete=models.PROTECT,
        related_name="opcoes_em_grupos",
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["nome"]
        constraints = [
            models.CheckConstraint(
                condition=Q(acrescimo_preco__gte=Decimal("0.00")),
                name="adicional_acrescimo_nao_negativo",
            ),
            models.UniqueConstraint(
                fields=["unidade", "grupo", "nome"],
                name="adicional_nome_unico_no_grupo",
            ),
        ]
        indexes = [
            models.Index(
                fields=["unidade", "grupo", "disponivel"],
                name="adicional_unidade_grupo_idx",
            )
        ]
        verbose_name = "adicional"
        verbose_name_plural = "adicionais"

    def __str__(self) -> str:
        return self.nome

    @property
    def nome_exibido(self) -> str:
        if self.produto_componente_id:
            return self.produto_componente.nome
        return self.nome

    def clean(self) -> None:
        super().clean()
        _garantir_recurso_da_mesma_unidade(
            unidade_id=self.unidade_id,
            recurso=self.grupo,
            nome_campo="grupo",
        )
        _garantir_recurso_da_mesma_unidade(
            unidade_id=self.unidade_id,
            recurso=self.produto_componente,
            nome_campo="produto_componente",
        )
