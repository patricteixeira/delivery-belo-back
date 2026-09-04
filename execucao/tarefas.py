from typing import Any

from celery import Task

from .models import TarefaMorta


class TarefaComRegistroDeFalha(Task):
    """Registra em `TarefaMorta` a tarefa que esgotou os retries.

    Serviço externo lento ou fora do ar vira atraso, nunca perda silenciosa.
    """

    autoretry_for = (Exception,)
    retry_backoff = True
    retry_jitter = True
    max_retries = 5

    def on_failure(
        self,
        exc: BaseException,
        task_id: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        einfo: Any,
    ) -> None:
        TarefaMorta.objects.create(
            nome_tarefa=self.name,
            payload={"args": list(args), "kwargs": dict(kwargs)},
            erro=str(exc),
            tentativas=self.request.retries + 1,
        )
