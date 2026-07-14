from django.db import models


class ConsultaSemEscopoDeUnidade(RuntimeError):
    pass


class ConsultaComEscopoDeUnidade(models.QuerySet):
    pass


class GerenciadorComEscopoDeUnidade(models.Manager):
    def get_queryset(self) -> ConsultaComEscopoDeUnidade:
        raise ConsultaSemEscopoDeUnidade(
            "Use .por_unidade(unidade): consulta sem unidade é proibida."
        )

    def por_unidade(self, unidade) -> ConsultaComEscopoDeUnidade:
        return self._consulta_base().filter(unidade=unidade)

    def sem_escopo(self) -> ConsultaComEscopoDeUnidade:
        return self._consulta_base()

    def _consulta_base(self) -> ConsultaComEscopoDeUnidade:
        return ConsultaComEscopoDeUnidade(
            model=self.model,
            using=self._db,
            hints=self._hints,
        )


class ModeloComEscopoDeUnidade(models.Model):
    unidade = models.ForeignKey(
        "unidades.Unidade",
        on_delete=models.PROTECT,
        related_name="+",
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    objetos = GerenciadorComEscopoDeUnidade()

    class Meta:
        abstract = True
