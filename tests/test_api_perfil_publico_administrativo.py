import json

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client

from unidades.models import PapelUsuarioUnidade, Unidade, VinculoUsuarioUnidade

ROTA_CSRF = "/api/autenticacao/csrf/"
SENHA_TESTE = "senha-segura-exclusiva-dos-testes"
EXPEDIENTE = [
    {"dia_semana": dia, "abre": "08:00", "fecha": "22:00"} for dia in range(7)
]
ENDERECO = {
    "cep": "30140-071",
    "logradouro": "Rua Antônio de Albuquerque",
    "numero": "123",
    "bairro": "Savassi",
    "cidade": "Belo Horizonte",
    "complemento": "",
}


def _rota(unidade: Unidade) -> str:
    return f"/api/administracao/unidades/{unidade.slug}/perfil-publico/"


def _criar_operador(unidade: Unidade, papel: str):
    usuario = get_user_model().objects.create_user(
        username=f"operador-perfil-{VinculoUsuarioUnidade.objects.count()}",
        password=SENHA_TESTE,
    )
    VinculoUsuarioUnidade.objects.create(usuario=usuario, unidade=unidade, papel=papel)
    return usuario


def _cliente_autenticado(usuario) -> Client:
    cliente = Client(enforce_csrf_checks=True)
    cliente.force_login(usuario)
    return cliente


def _obter_token_csrf(cliente: Client) -> str:
    resposta = cliente.get(ROTA_CSRF)
    assert resposta.status_code == 200
    return cliente.cookies[settings.CSRF_COOKIE_NAME].value


@pytest.mark.django_db
def test_perfil_publico_exige_gerente_ou_administrador() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-perfil-auth")
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)

    sem_sessao = Client().get(_rota(unidade))
    como_atendente = _cliente_autenticado(atendente).get(_rota(unidade))

    assert sem_sessao.status_code == 401
    assert sem_sessao.json()["erro"]["codigo"] == "NAO_AUTENTICADO"
    assert como_atendente.status_code == 403
    assert como_atendente.json()["erro"]["codigo"] == "SEM_PERMISSAO"


@pytest.mark.django_db
def test_gerente_consulta_perfil_atual_sem_cache() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh-perfil-leitura",
        identificador_whatsapp="nao-expor",
        horarios_funcionamento=EXPEDIENTE,
        endereco=ENDERECO,
    )
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)

    resposta = _cliente_autenticado(gerente).get(_rota(unidade))

    assert resposta.status_code == 200
    assert resposta.json() == {
        "endereco": ENDERECO,
        "horarios_funcionamento": EXPEDIENTE,
    }
    assert "no-store" in resposta.headers["Cache-Control"]


@pytest.mark.django_db
def test_gerente_altera_expediente_e_endereco() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-perfil-escrita")
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    cliente = _cliente_autenticado(gerente)
    token = _obter_token_csrf(cliente)

    resposta = cliente.patch(
        _rota(unidade),
        data=json.dumps({"horarios_funcionamento": EXPEDIENTE, "endereco": ENDERECO}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )

    unidade.refresh_from_db()

    assert resposta.status_code == 200
    assert unidade.horarios_funcionamento == EXPEDIENTE
    assert unidade.endereco == ENDERECO


@pytest.mark.django_db
def test_alteracao_parcial_preserva_o_campo_omitido() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh-perfil-parcial",
        endereco=ENDERECO,
    )
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    cliente = _cliente_autenticado(gerente)
    token = _obter_token_csrf(cliente)

    resposta = cliente.patch(
        _rota(unidade),
        data=json.dumps({"horarios_funcionamento": EXPEDIENTE}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )

    unidade.refresh_from_db()

    assert resposta.status_code == 200
    assert unidade.endereco == ENDERECO


@pytest.mark.django_db
def test_mutacao_exige_csrf() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-perfil-csrf")
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)

    resposta = _cliente_autenticado(gerente).patch(
        _rota(unidade),
        data=json.dumps({"horarios_funcionamento": []}),
        content_type="application/json",
    )

    assert resposta.status_code == 403
    assert resposta.json()["erro"]["codigo"] == "CSRF_INVALIDO"


@pytest.mark.django_db
def test_expediente_incoerente_recebe_erro_de_validacao() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-perfil-invalido")
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    cliente = _cliente_autenticado(gerente)
    token = _obter_token_csrf(cliente)

    resposta = cliente.patch(
        _rota(unidade),
        data=json.dumps(
            {
                "horarios_funcionamento": [
                    {"dia_semana": 0, "abre": "22:00", "fecha": "08:00"}
                ]
            }
        ),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"


@pytest.mark.django_db
def test_endereco_incompleto_recebe_erro_de_validacao() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-endereco-invalido")
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    cliente = _cliente_autenticado(gerente)
    token = _obter_token_csrf(cliente)

    resposta = cliente.patch(
        _rota(unidade),
        data=json.dumps({"endereco": {"cidade": "Belo Horizonte"}}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"


@pytest.mark.django_db
def test_isolamento_entre_unidades() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-perfil-isolado")
    outra = Unidade.objects.create(nome="Belô Café SP", slug="sp-perfil-isolado")
    _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.ADMIN_GERAL)

    resposta = _cliente_autenticado(gerente).get(_rota(outra))

    assert resposta.status_code == 403
