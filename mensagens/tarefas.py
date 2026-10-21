from celery import shared_task

from execucao.tarefas import TarefaComRegistroDeFalha
from unidades.models import Unidade

from .canal import desserializar_entrada
from .servicos import (
    enviar_aviso_estado,
    enviar_mensagens_pagamento,
    registrar_mensagem_recebida,
)


@shared_task(base=TarefaComRegistroDeFalha)
def processar_mensagem_recebida(unidade_id: int, entrada: dict) -> None:
    registrar_mensagem_recebida(
        unidade=Unidade.objects.get(pk=unidade_id),
        entrada=desserializar_entrada(entrada),
    )


@shared_task(base=TarefaComRegistroDeFalha)
def tarefa_enviar_mensagens_pagamento(pedido_id: int) -> None:
    enviar_mensagens_pagamento(pedido_id)


@shared_task(base=TarefaComRegistroDeFalha)
def tarefa_enviar_aviso_estado(pedido_id: int, evento_id: int) -> None:
    enviar_aviso_estado(pedido_id, evento_id)
