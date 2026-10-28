import logging

from celery import shared_task

from execucao.tarefas import TarefaComRegistroDeFalha
from unidades.models import Unidade

from .canal import desserializar_entrada
from .meta import interpretar_webhook_meta, registrar_status_meta
from .servicos import (
    enviar_aviso_estado,
    enviar_mensagens_pagamento,
    registrar_mensagem_recebida,
)

registro = logging.getLogger(__name__)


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


@shared_task(base=TarefaComRegistroDeFalha)
def processar_webhook_whatsapp(carga: dict) -> None:
    registrar_status_meta(carga)
    for entrada in interpretar_webhook_meta(carga):
        # O número de negócio da Meta resolve a unidade; desconhecido é ignorado.
        unidade = (
            Unidade.objects.exclude(identificador_whatsapp="")
            .filter(identificador_whatsapp=entrada.identificador_numero_negocio)
            .first()
        )
        if unidade is not None:
            registrar_mensagem_recebida(unidade=unidade, entrada=entrada)
            registro.info(
                "Mensagem do WhatsApp processada na unidade %s.", unidade.slug
            )
        else:
            registro.warning(
                "Evento de WhatsApp ignorado: número de negócio sem unidade."
            )
