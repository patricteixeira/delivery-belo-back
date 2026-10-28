import pytest
from django.core.management import call_command

from unidades.models import Unidade
from unidades.semeadura import (
    CasaSemUnidade,
    ler_casas_do_belo_cafe,
    semear_casas,
)
from unidades.servicos import (
    CAMPOS_OBRIGATORIOS_ENDERECO_UNIDADE,
    PerfilPublicoInvalido,
)

ENDERECO = {
    "cep": "30130-174",
    "logradouro": "Rua Sergipe",
    "numero": "1329",
    "bairro": "Savassi",
    "cidade": "Belo Horizonte",
    "complemento": "",
}

CASAS = {
    "casas": [
        {"slug": "casa-de-teste", "nome": "Casa Corrigida", "endereco": ENDERECO},
    ]
}

EXPEDIENTE = [{"dia_semana": 0, "abre": "07:00", "fecha": "22:00"}]


@pytest.fixture
def unidade() -> Unidade:
    return Unidade.objects.create(
        nome="Nome antigo",
        slug="casa-de-teste",
        endereco={
            "cep": "00000-000",
            "logradouro": "Rua Antiga",
            "numero": "1",
            "bairro": "Bairro Antigo",
            "cidade": "Cidade Antiga",
            "complemento": "Loja 9",
        },
        horarios_funcionamento=EXPEDIENTE,
    )


@pytest.mark.django_db
def test_corrige_nome_e_endereco_da_casa(unidade: Unidade) -> None:
    resumos = semear_casas(CASAS)

    unidade.refresh_from_db()

    assert unidade.nome == "Casa Corrigida"
    assert unidade.endereco == ENDERECO
    assert resumos[0].nome_alterado is True
    assert resumos[0].endereco_alterado is True


@pytest.mark.django_db
def test_nao_toca_no_expediente(unidade: Unidade) -> None:
    semear_casas(CASAS)

    unidade.refresh_from_db()

    assert unidade.horarios_funcionamento == EXPEDIENTE


@pytest.mark.django_db
def test_semeadura_repetida_nao_grava_de_novo(unidade: Unidade) -> None:
    semear_casas(CASAS)
    unidade.refresh_from_db()
    gravado_em = unidade.atualizado_em

    resumos = semear_casas(CASAS)

    unidade.refresh_from_db()

    assert resumos[0].nome_alterado is False
    assert resumos[0].endereco_alterado is False
    assert unidade.atualizado_em == gravado_em


@pytest.mark.django_db
def test_simulacao_nao_toca_no_banco(unidade: Unidade) -> None:
    resumos = semear_casas(CASAS, apenas_simular=True)

    unidade.refresh_from_db()

    assert unidade.nome == "Nome antigo"
    assert resumos[0].nome_alterado is True


@pytest.mark.django_db
def test_recusa_casa_sem_unidade() -> None:
    with pytest.raises(CasaSemUnidade, match="casa-de-teste"):
        semear_casas(CASAS)


@pytest.mark.django_db
def test_recusa_endereco_incompleto(unidade: Unidade) -> None:
    sem_cep = {"casas": [{**CASAS["casas"][0], "endereco": {"logradouro": "Rua X"}}]}

    with pytest.raises(PerfilPublicoInvalido):
        semear_casas(sem_cep)

    unidade.refresh_from_db()

    assert unidade.nome == "Nome antigo"


@pytest.mark.django_db
def test_comando_corrige_o_endereco_das_duas_casas() -> None:
    Unidade.objects.create(nome="Belô Café Savassi", slug="bh")
    Unidade.objects.create(nome="Belô Café Jardins", slug="sp")

    call_command("semear_unidades")

    bh = Unidade.objects.get(slug="bh")
    sp = Unidade.objects.get(slug="sp")

    assert bh.endereco["logradouro"] == "Rua Sergipe"
    assert bh.endereco["bairro"] == "Savassi"
    assert sp.endereco["logradouro"] == "Rua Padre João Manuel"
    assert sp.endereco["bairro"] == "Cerqueira César"


@pytest.mark.django_db
def test_comando_preserva_a_designacao_das_casas() -> None:
    """Savassi e Jardins são o nome das casas no projeto, não o bairro do endereço."""
    Unidade.objects.create(nome="Belô Café Savassi", slug="bh")
    Unidade.objects.create(nome="Belô Café Jardins", slug="sp")

    call_command("semear_unidades")

    assert Unidade.objects.get(slug="bh").nome == "Belô Café Savassi"
    assert Unidade.objects.get(slug="sp").nome == "Belô Café Jardins"


@pytest.mark.django_db
def test_semeadura_grava_numero_whatsapp_de_bh() -> None:
    Unidade.objects.create(nome="Belô Café Savassi", slug="bh")
    Unidade.objects.create(nome="Belô Café Jardins", slug="sp")

    call_command("semear_unidades")

    assert Unidade.objects.get(slug="bh").numero_whatsapp == "+5531990971329"
    assert Unidade.objects.get(slug="sp").numero_whatsapp == ""


def test_casas_do_belo_cafe_descrevem_as_duas_unidades() -> None:
    casas = ler_casas_do_belo_cafe()

    assert [casa["slug"] for casa in casas["casas"]] == ["bh", "sp"]
    assert casas["procedencia"]["consultado_em"]

    for casa in casas["casas"]:
        assert casa["nome"].strip()
        for campo in CAMPOS_OBRIGATORIOS_ENDERECO_UNIDADE:
            assert casa["endereco"][campo].strip()
