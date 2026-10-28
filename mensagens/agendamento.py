"""Porta de entrada de `pedidos` para os avisos do bot.

Sem imports de domínio no topo: `pedidos.servicos` importa este módulo, e as tarefas
importam `pedidos`. Falhas da fila ficam na caixa de reprocessamento.
"""

import logging

from kombu.exceptions import OperationalError

registro = logging.getLogger(__name__)


def _preservar_aviso(nome_tarefa: str, argumentos: list, parametros: dict) -> None:
    from execucao.models import TarefaMorta

    TarefaMorta.objects.create(
        nome_tarefa=nome_tarefa,
        payload={"args": argumentos, "kwargs": parametros},
        erro="Fila de WhatsApp indisponível; reprocessamento necessário.",
        tentativas=0,
    )
    registro.error(
        "Aviso de WhatsApp preservado para reprocessamento: %s.", nome_tarefa
    )


def agendar_mensagens_pagamento(pedido_id: int) -> None:
    from .tarefas import tarefa_enviar_mensagens_pagamento

    try:
        tarefa_enviar_mensagens_pagamento.delay(pedido_id)
    except (OperationalError, ConnectionError):
        _preservar_aviso(tarefa_enviar_mensagens_pagamento.name, [pedido_id], {})


def agendar_aviso_estado(pedido_id: int, evento_id: int) -> None:
    from pedidos.servicos import JANELA_DESFAZER

    from .tarefas import tarefa_enviar_aviso_estado

    # O aviso espera o prazo de desfazer; a tarefa confere se a transição continua
    # valendo antes de enviar.
    try:
        tarefa_enviar_aviso_estado.apply_async(
            kwargs={"pedido_id": pedido_id, "evento_id": evento_id},
            countdown=int(JANELA_DESFAZER.total_seconds()),
        )
    except (OperationalError, ConnectionError):
        _preservar_aviso(
            tarefa_enviar_aviso_estado.name,
            [],
            {"pedido_id": pedido_id, "evento_id": evento_id},
        )
