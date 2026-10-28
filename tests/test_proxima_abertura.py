from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from unidades.models import Unidade
from unidades.servicos import calcular_proxima_abertura

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
TODOS_OS_DIAS = [
    {"dia_semana": dia, "abre": "08:00", "fecha": "22:00"} for dia in range(7)
]


def _local(dia: int, hora: int, minuto: int = 0) -> datetime:
    # 25/09/2026 é uma sexta-feira.
    return datetime(2026, 9, dia, hora, minuto, tzinfo=SAO_PAULO)


def _unidade(horarios) -> Unidade:
    return Unidade(slug="bh", nome="BH", horarios_funcionamento=horarios)


def test_depois_do_fechamento_abre_amanha():
    assert calcular_proxima_abertura(_unidade(TODOS_OS_DIAS), _local(25, 23)) == (
        _local(26, 8)
    )


def test_madrugada_abre_hoje():
    assert calcular_proxima_abertura(_unidade(TODOS_OS_DIAS), _local(26, 2)) == (
        _local(26, 8)
    )


def test_com_a_casa_aberta_retorna_a_proxima_abertura():
    assert calcular_proxima_abertura(_unidade(TODOS_OS_DIAS), _local(25, 15)) == (
        _local(26, 8)
    )


def test_pula_dias_sem_expediente():
    dias_uteis = [h for h in TODOS_OS_DIAS if h["dia_semana"] < 5]

    assert calcular_proxima_abertura(_unidade(dias_uteis), _local(26, 10)) == (
        _local(28, 8)
    )


def test_respeita_minutos_da_abertura():
    meia_hora = [{"dia_semana": 5, "abre": "08:30", "fecha": "21:00"}]

    assert calcular_proxima_abertura(_unidade(meia_hora), _local(26, 8, 10)) == (
        _local(26, 8, 30)
    )


def test_expediente_vazio_retorna_none():
    assert calcular_proxima_abertura(_unidade([]), _local(25, 15)) is None


@pytest.mark.django_db
def test_usa_o_fuso_da_unidade_e_o_relogio_do_servidor(monkeypatch):
    unidade = Unidade.objects.create(
        slug="bh", nome="BH", horarios_funcionamento=TODOS_OS_DIAS
    )
    monkeypatch.setattr(
        "unidades.servicos.timezone.now",
        lambda: datetime(2026, 9, 26, 2, 0, tzinfo=ZoneInfo("UTC")),
    )

    # 02:00 UTC é 23:00 de sexta em São Paulo.
    assert calcular_proxima_abertura(unidade) == _local(26, 8)
