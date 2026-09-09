from django.db import models


class TarefaMorta(models.Model):
    """Caixa de reprocesso manual: tarefa que esgotou os retries.

    Deliberadamente simples, sem dead-letter sofisticado — a este volume, o que
    resolve é alguém olhar a lista e reprocessar.
    """

    nome_tarefa = models.CharField(max_length=200)
    payload = models.JSONField(default=dict, blank=True)
    erro = models.TextField()
    tentativas = models.PositiveSmallIntegerField(default=0)
    criado_em = models.DateTimeField(auto_now_add=True)
    reprocessado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "tarefa morta"
        verbose_name_plural = "tarefas mortas"

    def __str__(self) -> str:
        return f"{self.nome_tarefa} em {self.criado_em:%d/%m/%Y %H:%M}"
