from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models

from unidades.escopo import (
    ConsultaComEscopoDeUnidade,
    GerenciadorComEscopoDeUnidade,
    ModeloComEscopoDeUnidade,
)


class RegistroImutavel(PermissionError):
    pass


class ConsultaAuditoria(ConsultaComEscopoDeUnidade):
    def update(self, **kwargs):
        raise RegistroImutavel("A auditoria não pode ser alterada.")

    def delete(self):
        raise RegistroImutavel("A auditoria não pode ser excluída.")


class GerenciadorAuditoria(GerenciadorComEscopoDeUnidade):
    def _consulta_base(self):
        return ConsultaAuditoria(model=self.model, using=self._db, hints=self._hints)


class EventoAuditoria(ModeloComEscopoDeUnidade):
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    ator = models.CharField(max_length=150)
    acao = models.CharField(max_length=32)
    recurso = models.CharField(max_length=80)
    recurso_id = models.PositiveBigIntegerField(null=True)
    caminho = models.CharField(max_length=300)
    antes = models.JSONField(null=True, encoder=DjangoJSONEncoder)
    depois = models.JSONField(null=True, encoder=DjangoJSONEncoder)
    objetos = GerenciadorAuditoria()

    class Meta:
        ordering = ["-criado_em", "-id"]
        indexes = [
            models.Index(
                fields=["unidade", "-criado_em"], name="auditoria_unidade_data"
            )
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RegistroImutavel("A auditoria não pode ser alterada.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RegistroImutavel("A auditoria não pode ser excluída.")
