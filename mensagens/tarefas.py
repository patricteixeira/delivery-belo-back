from celery import shared_task

from execucao.tarefas import TarefaComRegistroDeFalha
from unidades.models import Unidade

from .canal import desserializar_entrada
from .servicos import registrar_mensagem_recebida


@shared_task(base=TarefaComRegistroDeFalha)
def processar_mensagem_recebida(unidade_id: int, entrada: dict) -> None:
    registrar_mensagem_recebida(
        unidade=Unidade.objects.get(pk=unidade_id),
        entrada=desserializar_entrada(entrada),
    )
