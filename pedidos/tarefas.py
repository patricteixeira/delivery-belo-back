import logging

from celery import shared_task
from django.conf import settings
from django.core.cache import cache

from execucao.tarefas import TarefaComRegistroDeFalha

from .ifood_sob_demanda import EntregaIfoodIndisponivel
from .servicos_ifood import processar_entregas_ifood, sincronizar_entregas_ifood

registro = logging.getLogger(__name__)


@shared_task(base=TarefaComRegistroDeFalha)
def solicitar_entregas_ifood() -> None:
    processar_entregas_ifood()


@shared_task(base=TarefaComRegistroDeFalha, autoretry_for=())
def consultar_eventos_ifood() -> None:
    """A próxima consulta já está agendada. Nunca repete a chamada de entregador."""
    if not settings.IFOOD_ENTREGA_AUTOMATICA_UNIDADE:
        return
    chave = f"ifood:falhas-polling:{settings.IFOOD_LOJA_ID}"
    try:
        sincronizar_entregas_ifood()
    except EntregaIfoodIndisponivel:
        cache.add(chave, 0, timeout=900)
        falhas = cache.incr(chave)
        if falhas >= 3:
            registro.error(
                "iFood sem sincronização após %s falhas consecutivas", falhas
            )
        raise
    else:
        cache.delete(chave)
