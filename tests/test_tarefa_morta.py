import pytest
from celery import shared_task

from execucao.models import TarefaMorta
from execucao.tarefas import TarefaComRegistroDeFalha


@shared_task(base=TarefaComRegistroDeFalha, bind=True, max_retries=0)
def tarefa_que_sempre_falha(self, valor: int) -> None:
    raise RuntimeError(f"falhou com {valor}")


@shared_task(base=TarefaComRegistroDeFalha)
def tarefa_que_conclui() -> str:
    return "ok"


@pytest.mark.django_db
def test_registra_tarefa_morta_quando_os_retries_esgotam() -> None:
    with pytest.raises(RuntimeError):
        tarefa_que_sempre_falha.apply(args=(7,), throw=False).get()

    morta = TarefaMorta.objects.get()

    assert "tarefa_que_sempre_falha" in morta.nome_tarefa
    assert morta.payload == {"args": [7], "kwargs": {}}
    assert "falhou com 7" in morta.erro
    assert morta.reprocessado_em is None


@pytest.mark.django_db
def test_tarefa_que_conclui_nao_deixa_registro() -> None:
    assert tarefa_que_conclui.apply().get() == "ok"
    assert TarefaMorta.objects.count() == 0
