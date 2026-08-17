import pytest

from unidades.migrations import semear_expediente
from unidades.models import Unidade

EXPEDIENTE_PADRAO = [
    {"dia_semana": dia, "abre": "08:00", "fecha": "22:00"} for dia in range(7)
]


@pytest.mark.django_db
def test_semeia_expediente_das_unidades_sem_horario() -> None:
    unidade = Unidade.objects.create(nome="Sem", slug="sem-expediente")

    semear_expediente(Unidade)

    unidade.refresh_from_db()

    assert unidade.horarios_funcionamento == EXPEDIENTE_PADRAO


@pytest.mark.django_db
def test_nao_sobrescreve_expediente_ja_ajustado() -> None:
    unidade = Unidade.objects.create(
        nome="Com",
        slug="com-expediente",
        horarios_funcionamento=[{"dia_semana": 2, "abre": "09:00", "fecha": "18:00"}],
    )

    semear_expediente(Unidade)

    unidade.refresh_from_db()

    assert unidade.horarios_funcionamento == [
        {"dia_semana": 2, "abre": "09:00", "fecha": "18:00"}
    ]


@pytest.mark.django_db
def test_semeadura_e_repetivel_sem_efeito_adicional() -> None:
    """Reexecutar a migração não pode duplicar nem alterar o que já foi semeado."""
    unidade = Unidade.objects.create(nome="Repetida", slug="repetida-expediente")

    semear_expediente(Unidade)
    semear_expediente(Unidade)

    unidade.refresh_from_db()

    assert unidade.horarios_funcionamento == EXPEDIENTE_PADRAO
