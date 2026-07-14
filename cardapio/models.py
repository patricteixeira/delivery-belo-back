from django.db import models

from unidades.escopo import ModeloComEscopoDeUnidade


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
