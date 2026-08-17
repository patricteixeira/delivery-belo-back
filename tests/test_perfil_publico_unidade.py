import pytest

from unidades.models import Unidade
from unidades.servicos import PerfilPublicoInvalido, alterar_perfil_publico

ENDERECO_VALIDO = {
    "cep": "30140-071",
    "logradouro": "Rua Antônio de Albuquerque",
    "numero": "123",
    "bairro": "Savassi",
    "cidade": "Belo Horizonte",
    "complemento": "Loja 2",
}


def _unidade(**extras) -> Unidade:
    return Unidade.objects.create(
        nome="Belô Café BH",
        slug=f"bh-perfil-{Unidade.objects.count()}",
        **extras,
    )


@pytest.mark.django_db
def test_ordena_expediente_por_dia_da_semana() -> None:
    unidade = _unidade()

    alterar_perfil_publico(
        unidade=unidade,
        alteracoes={
            "horarios_funcionamento": [
                {"dia_semana": 3, "abre": "08:00", "fecha": "22:00"},
                {"dia_semana": 0, "abre": "08:00", "fecha": "22:00"},
            ]
        },
    )

    unidade.refresh_from_db()

    assert [h["dia_semana"] for h in unidade.horarios_funcionamento] == [0, 3]


@pytest.mark.django_db
def test_recusa_dia_repetido() -> None:
    unidade = _unidade()

    with pytest.raises(PerfilPublicoInvalido) as erro:
        alterar_perfil_publico(
            unidade=unidade,
            alteracoes={
                "horarios_funcionamento": [
                    {"dia_semana": 1, "abre": "08:00", "fecha": "12:00"},
                    {"dia_semana": 1, "abre": "14:00", "fecha": "22:00"},
                ]
            },
        )

    assert erro.value.campo == "horarios_funcionamento"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "horario",
    [
        {"dia_semana": 7, "abre": "08:00", "fecha": "22:00"},
        {"dia_semana": -1, "abre": "08:00", "fecha": "22:00"},
        {"dia_semana": "segunda", "abre": "08:00", "fecha": "22:00"},
        {"dia_semana": True, "abre": "08:00", "fecha": "22:00"},
        {"dia_semana": 0, "abre": "8:00", "fecha": "22:00"},
        {"dia_semana": 0, "abre": "08:00", "fecha": "24:00"},
        {"dia_semana": 0, "abre": "08:60", "fecha": "22:00"},
        {"dia_semana": 0, "abre": "22:00", "fecha": "08:00"},
        {"dia_semana": 0, "abre": "08:00", "fecha": "08:00"},
        {"dia_semana": 0, "abre": "08:00"},
    ],
)
def test_recusa_expediente_invalido(horario: dict) -> None:
    unidade = _unidade()

    with pytest.raises(PerfilPublicoInvalido):
        alterar_perfil_publico(
            unidade=unidade,
            alteracoes={"horarios_funcionamento": [horario]},
        )


@pytest.mark.django_db
def test_aceita_expediente_vazio_como_casa_sem_atendimento() -> None:
    unidade = _unidade(
        horarios_funcionamento=[{"dia_semana": 0, "abre": "08:00", "fecha": "22:00"}]
    )

    alterar_perfil_publico(unidade=unidade, alteracoes={"horarios_funcionamento": []})

    unidade.refresh_from_db()

    assert unidade.horarios_funcionamento == []


@pytest.mark.django_db
def test_normaliza_endereco_completo_e_apara_espacos() -> None:
    unidade = _unidade()

    alterar_perfil_publico(
        unidade=unidade,
        alteracoes={"endereco": {**ENDERECO_VALIDO, "bairro": "  Savassi  "}},
    )

    unidade.refresh_from_db()

    assert unidade.endereco["bairro"] == "Savassi"
    assert unidade.endereco["complemento"] == "Loja 2"


@pytest.mark.django_db
def test_aceita_endereco_vazio_como_nao_informado() -> None:
    unidade = _unidade(endereco=ENDERECO_VALIDO)

    alterar_perfil_publico(unidade=unidade, alteracoes={"endereco": {}})

    unidade.refresh_from_db()

    assert unidade.endereco == {}


@pytest.mark.django_db
@pytest.mark.parametrize("ausente", ["cep", "logradouro", "numero", "bairro", "cidade"])
def test_recusa_endereco_sem_campo_obrigatorio(ausente: str) -> None:
    unidade = _unidade()
    endereco = {
        campo: valor for campo, valor in ENDERECO_VALIDO.items() if campo != ausente
    }

    with pytest.raises(PerfilPublicoInvalido) as erro:
        alterar_perfil_publico(unidade=unidade, alteracoes={"endereco": endereco})

    assert erro.value.campo == "endereco"


@pytest.mark.django_db
def test_recusa_endereco_com_campo_obrigatorio_em_branco() -> None:
    unidade = _unidade()

    with pytest.raises(PerfilPublicoInvalido):
        alterar_perfil_publico(
            unidade=unidade,
            alteracoes={"endereco": {**ENDERECO_VALIDO, "cidade": "   "}},
        )


@pytest.mark.django_db
def test_complemento_e_opcional() -> None:
    unidade = _unidade()
    endereco = {
        campo: valor
        for campo, valor in ENDERECO_VALIDO.items()
        if campo != "complemento"
    }

    alterar_perfil_publico(unidade=unidade, alteracoes={"endereco": endereco})

    unidade.refresh_from_db()

    assert unidade.endereco["complemento"] == ""


@pytest.mark.django_db
def test_alteracao_parcial_preserva_o_outro_campo() -> None:
    unidade = _unidade(endereco=ENDERECO_VALIDO)

    alterar_perfil_publico(
        unidade=unidade,
        alteracoes={
            "horarios_funcionamento": [
                {"dia_semana": 0, "abre": "08:00", "fecha": "22:00"}
            ]
        },
    )

    unidade.refresh_from_db()

    assert unidade.endereco["cidade"] == "Belo Horizonte"
