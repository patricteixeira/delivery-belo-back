from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from unidades.models import Unidade
from unidades.servicos import calcular_aberto_agora

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
EXPEDIENTE = [
    {"dia_semana": dia, "abre": "08:00", "fecha": "22:00"} for dia in range(7)
]

# 17 de agosto de 2026 é uma segunda-feira, portanto dia_semana 0.
SEGUNDA = 17


def _unidade(**extras) -> Unidade:
    return Unidade.objects.create(
        nome="Belô Café BH",
        slug=f"bh-aberto-{Unidade.objects.count()}",
        **extras,
    )


def _momento(hora: int, minuto: int = 0, dia: int = SEGUNDA) -> datetime:
    return datetime(2026, 8, dia, hora, minuto, tzinfo=SAO_PAULO)


@pytest.mark.django_db
def test_confirma_que_a_data_de_referencia_e_segunda_feira() -> None:
    assert _momento(12).weekday() == 0


@pytest.mark.django_db
def test_aberta_dentro_do_expediente() -> None:
    unidade = _unidade(horarios_funcionamento=EXPEDIENTE)

    assert calcular_aberto_agora(unidade, _momento(12)) is True


@pytest.mark.django_db
def test_fechada_antes_da_abertura_e_depois_do_fechamento() -> None:
    unidade = _unidade(horarios_funcionamento=EXPEDIENTE)

    assert calcular_aberto_agora(unidade, _momento(7, 59)) is False
    assert calcular_aberto_agora(unidade, _momento(23)) is False


@pytest.mark.django_db
def test_bordas_do_intervalo() -> None:
    """Aberta no instante exato da abertura; fechada no instante exato do fechamento."""
    unidade = _unidade(horarios_funcionamento=EXPEDIENTE)

    assert calcular_aberto_agora(unidade, _momento(8, 0)) is True
    assert calcular_aberto_agora(unidade, _momento(21, 59)) is True
    assert calcular_aberto_agora(unidade, _momento(22, 0)) is False


@pytest.mark.django_db
def test_fechada_em_dia_sem_expediente() -> None:
    unidade = _unidade(
        horarios_funcionamento=[{"dia_semana": 6, "abre": "08:00", "fecha": "22:00"}]
    )

    assert calcular_aberto_agora(unidade, _momento(12)) is False


@pytest.mark.django_db
def test_fechada_quando_nao_ha_expediente_configurado() -> None:
    unidade = _unidade(horarios_funcionamento=[])

    assert calcular_aberto_agora(unidade, _momento(12)) is False


@pytest.mark.django_db
def test_usa_o_fuso_da_propria_unidade() -> None:
    """23h em São Paulo é 19h em Los Angeles: o mesmo instante, dois estados."""
    brasileira = _unidade(horarios_funcionamento=EXPEDIENTE)
    americana = _unidade(
        horarios_funcionamento=EXPEDIENTE,
        fuso_horario="America/Los_Angeles",
    )
    momento = _momento(23)

    assert calcular_aberto_agora(brasileira, momento) is False
    assert calcular_aberto_agora(americana, momento) is True
