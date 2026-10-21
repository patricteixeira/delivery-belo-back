"""Porta de entrada de `pedidos` para os avisos do bot.

Sem imports de domínio no topo: `pedidos.servicos` importa este módulo, e as tarefas
importam `pedidos`. Fila indisponível vira aviso perdido, nunca pedido travado.
"""

from kombu.exceptions import OperationalError


def agendar_mensagens_pagamento(pedido_id: int) -> None:
    from .tarefas import tarefa_enviar_mensagens_pagamento

    try:
        tarefa_enviar_mensagens_pagamento.delay(pedido_id)
    except OperationalError:
        return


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
    except OperationalError:
        return
