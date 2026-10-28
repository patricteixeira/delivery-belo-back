import pytest
from kombu.exceptions import OperationalError

from execucao.models import TarefaMorta
from mensagens.agendamento import agendar_aviso_estado, agendar_mensagens_pagamento


@pytest.mark.django_db
@pytest.mark.parametrize("tipo", ["pagamento", "estado"])
def test_falha_da_fila_preserva_aviso_para_reprocessamento(tipo, monkeypatch):
    def indisponivel(*_args, **_kwargs):
        raise OperationalError("detalhe-privado-da-fila")

    if tipo == "pagamento":
        tarefa = "tarefa_enviar_mensagens_pagamento"
        monkeypatch.setattr(f"mensagens.tarefas.{tarefa}.delay", indisponivel)
        agendar_mensagens_pagamento(42)
        esperado = {"args": [42], "kwargs": {}}
    else:
        tarefa = "tarefa_enviar_aviso_estado"
        monkeypatch.setattr(f"mensagens.tarefas.{tarefa}.apply_async", indisponivel)
        agendar_aviso_estado(42, 7)
        esperado = {"args": [], "kwargs": {"pedido_id": 42, "evento_id": 7}}

    registro = TarefaMorta.objects.get()
    assert registro.nome_tarefa == f"mensagens.tarefas.{tarefa}"
    assert registro.payload == esperado
    assert registro.tentativas == 0
    assert registro.reprocessado_em is None
    assert "detalhe-privado" not in registro.erro
