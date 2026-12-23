import logging

from celery import shared_task
from django.core.cache import cache

from execucao.tarefas import TarefaComRegistroDeFalha

from .alertas import chave_consulta_pix
from .gateway import GatewayPixIndisponivel
from .models import MetodoPagamento
from .servicos import (
    conciliar_evento_pagamento,
    consultar_cobrancas_para_expiracao,
    consultar_cobrancas_para_verificacao,
    estornar_com_ator,
)
from .servicos_devolucoes import executar_devolucao_pix, recuperar_devolucoes_pendentes

registro = logging.getLogger(__name__)


@shared_task(base=TarefaComRegistroDeFalha)
def executar_devolucao(devolucao_id: int) -> None:
    executar_devolucao_pix(devolucao_id)


@shared_task(base=TarefaComRegistroDeFalha)
def verificar_devolucoes() -> None:
    recuperar_devolucoes_pendentes()


@shared_task(base=TarefaComRegistroDeFalha)
def processar_evento_pagamento(
    identificador_gateway: str, expirar_vencido: bool = False
) -> None:
    conciliar_evento_pagamento(identificador_gateway, expirar_vencido=expirar_vencido)


@shared_task(base=TarefaComRegistroDeFalha)
def expirar_pagamentos_pendentes() -> None:
    for identificador in consultar_cobrancas_para_expiracao():
        processar_evento_pagamento.delay(identificador, expirar_vencido=True)


@shared_task(base=TarefaComRegistroDeFalha)
def verificar_pagamentos_pendentes(metodo: str | None = None) -> None:
    for identificador in consultar_cobrancas_para_verificacao(metodo):
        processar_evento_pagamento.delay(identificador)


@shared_task(base=TarefaComRegistroDeFalha)
def conciliar_pix_periodico(identificador_gateway: str) -> None:
    try:
        conciliar_evento_pagamento(identificador_gateway)
    except GatewayPixIndisponivel:
        # A consulta seguinte já está agendada, sem retries simultâneos.
        cache.set(chave_consulta_pix(identificador_gateway), True, timeout=65)
        registro.warning("Consulta periódica de Pix indisponível neste ciclo.")
    else:
        cache.delete(chave_consulta_pix(identificador_gateway))


@shared_task(base=TarefaComRegistroDeFalha)
def verificar_pix_pendentes() -> None:
    for identificador in consultar_cobrancas_para_verificacao(MetodoPagamento.PIX):
        conciliar_pix_periodico.apply_async(args=(identificador,), expires=25)


@shared_task(base=TarefaComRegistroDeFalha)
def executar_estorno(pagamento_id: int, ator_id: int) -> None:
    estornar_com_ator(pagamento_id, ator_id)
