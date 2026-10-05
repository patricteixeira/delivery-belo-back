from celery import shared_task

from execucao.tarefas import TarefaComRegistroDeFalha

from .servicos import (
    conciliar_evento_pagamento,
    consultar_cobrancas_para_expiracao,
    consultar_cobrancas_para_verificacao,
    estornar_com_ator,
)
from .servicos_devolucoes import executar_devolucao_pix, recuperar_devolucoes_pendentes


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
def verificar_pagamentos_pendentes() -> None:
    for identificador in consultar_cobrancas_para_verificacao():
        processar_evento_pagamento.delay(identificador)


@shared_task(base=TarefaComRegistroDeFalha)
def executar_estorno(pagamento_id: int, ator_id: int) -> None:
    estornar_com_ator(pagamento_id, ator_id)
