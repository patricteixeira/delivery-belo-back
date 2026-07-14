import json

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client

from unidades.models import (
    PapelUsuarioUnidade,
    Unidade,
    VinculoUsuarioUnidade,
)

ROTA_CSRF = "/api/autenticacao/csrf/"
ROTA_ENTRAR = "/api/autenticacao/entrar/"
ROTA_SESSAO = "/api/autenticacao/sessao/"
ROTA_SAIR = "/api/autenticacao/sair/"
SENHA_TESTE = "senha-segura-exclusiva-dos-testes"


def _criar_usuario(*, nome_usuario: str = "maria", ativo: bool = True):
    return get_user_model().objects.create_user(
        username=nome_usuario,
        password=SENHA_TESTE,
        first_name="Maria",
        last_name="Silva",
        email=f"{nome_usuario}@exemplo.com.br",
        is_active=ativo,
    )


def _preparar_csrf(cliente: Client) -> str:
    resposta = cliente.get(ROTA_CSRF)
    assert resposta.status_code == 200
    return cliente.cookies[settings.CSRF_COOKIE_NAME].value


def _entrar(cliente: Client, *, nome_usuario: str = "maria"):
    token_csrf = _preparar_csrf(cliente)
    return cliente.post(
        ROTA_ENTRAR,
        data=json.dumps(
            {
                "identificador": nome_usuario,
                "senha": SENHA_TESTE,
            }
        ),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_csrf,
    )


@pytest.mark.django_db
def test_bootstrap_csrf_configura_cookie_legivel_pelo_frontend() -> None:
    cliente = Client(enforce_csrf_checks=True)

    resposta = cliente.get(ROTA_CSRF)

    assert resposta.status_code == 200
    assert resposta.json() == {"estado": "csrf_configurado"}
    assert "no-store" in resposta["Cache-Control"]
    cookie = resposta.cookies[settings.CSRF_COOKIE_NAME]
    assert cookie.value
    assert not cookie["httponly"]
    assert cookie["samesite"] == "Lax"


@pytest.mark.django_db
def test_login_sem_csrf_e_recusado_no_envelope_padrao() -> None:
    _criar_usuario()
    cliente = Client(enforce_csrf_checks=True)

    resposta = cliente.post(
        ROTA_ENTRAR,
        data=json.dumps(
            {
                "identificador": "maria",
                "senha": SENHA_TESTE,
            }
        ),
        content_type="application/json",
    )

    assert resposta.status_code == 403
    assert resposta.json() == {
        "erro": {
            "codigo": "CSRF_INVALIDO",
            "mensagem": "Token CSRF ausente ou inválido.",
        }
    }
    assert settings.SESSION_COOKIE_NAME not in resposta.cookies


@pytest.mark.django_db
def test_credenciais_invalidas_nao_revelam_se_usuario_existe() -> None:
    _criar_usuario()
    cliente = Client(enforce_csrf_checks=True)
    token_csrf = _preparar_csrf(cliente)

    respostas = [
        cliente.post(
            ROTA_ENTRAR,
            data=json.dumps({"identificador": "maria", "senha": "senha-incorreta"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token_csrf,
            REMOTE_ADDR="198.51.100.10",
        ),
        cliente.post(
            ROTA_ENTRAR,
            data=json.dumps(
                {"identificador": "usuario-inexistente", "senha": "senha-incorreta"}
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token_csrf,
            REMOTE_ADDR="198.51.100.11",
        ),
    ]

    assert [resposta.status_code for resposta in respostas] == [401, 401]
    assert respostas[0].json() == respostas[1].json()
    assert respostas[0].json() == {
        "erro": {
            "codigo": "CREDENCIAIS_INVALIDAS",
            "mensagem": "Credenciais inválidas.",
        }
    }


@pytest.mark.django_db
def test_login_rotaciona_sessao_e_retorna_apenas_vinculos_publicaveis() -> None:
    usuario = _criar_usuario()
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp")
    unidade_inativa = Unidade.objects.create(
        nome="Belô Café Inativa",
        slug="inativa",
        ativo=False,
    )
    VinculoUsuarioUnidade.objects.create(
        usuario=usuario,
        unidade=unidade_bh,
        papel=PapelUsuarioUnidade.GERENTE_UNIDADE,
    )
    VinculoUsuarioUnidade.objects.create(
        usuario=usuario,
        unidade=unidade_sp,
        papel=PapelUsuarioUnidade.ATENDENTE,
        ativo=False,
    )
    VinculoUsuarioUnidade.objects.create(
        usuario=usuario,
        unidade=unidade_inativa,
        papel=PapelUsuarioUnidade.ADMIN_GERAL,
    )
    cliente = Client(enforce_csrf_checks=True)
    sessao_anonima = cliente.session
    sessao_anonima["marcador"] = "antes-do-login"
    sessao_anonima.save()
    chave_anonima = cliente.cookies[settings.SESSION_COOKIE_NAME].value
    token_antes_login = _preparar_csrf(cliente)

    resposta = cliente.post(
        ROTA_ENTRAR,
        data=json.dumps(
            {
                "identificador": "  maria  ",
                "senha": SENHA_TESTE,
            }
        ),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_antes_login,
    )

    assert resposta.status_code == 200
    assert "no-store" in resposta["Cache-Control"]
    assert resposta.json() == {
        "usuario": {
            "id": usuario.id,
            "nome_usuario": "maria",
            "nome_completo": "Maria Silva",
            "email": "maria@exemplo.com.br",
        },
        "unidades": [
            {
                "id": unidade_bh.id,
                "nome": "Belô Café BH",
                "slug": "bh",
                "papel": PapelUsuarioUnidade.GERENTE_UNIDADE,
            }
        ],
    }
    assert cliente.cookies[settings.SESSION_COOKIE_NAME].value != chave_anonima
    assert cliente.cookies[settings.SESSION_COOKIE_NAME]["httponly"]
    assert cliente.cookies[settings.SESSION_COOKIE_NAME]["samesite"] == "Lax"
    assert cliente.cookies[settings.CSRF_COOKIE_NAME].value != token_antes_login
    assert cliente.session["_auth_user_id"] == str(usuario.id)


@pytest.mark.django_db
def test_consulta_da_sessao_exige_autenticacao_e_repete_o_contexto_atual() -> None:
    usuario = _criar_usuario()
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    VinculoUsuarioUnidade.objects.create(
        usuario=usuario,
        unidade=unidade,
        papel=PapelUsuarioUnidade.ATENDENTE,
    )
    cliente_anonimo = Client(enforce_csrf_checks=True)

    resposta_anonima = cliente_anonimo.get(ROTA_SESSAO)

    assert resposta_anonima.status_code == 401
    assert resposta_anonima.json() == {
        "erro": {
            "codigo": "NAO_AUTENTICADO",
            "mensagem": "Autenticação necessária.",
        }
    }

    cliente_autenticado = Client(enforce_csrf_checks=True)
    assert _entrar(cliente_autenticado).status_code == 200
    resposta_autenticada = cliente_autenticado.get(ROTA_SESSAO)

    assert resposta_autenticada.status_code == 200
    assert "no-store" in resposta_autenticada["Cache-Control"]
    assert resposta_autenticada.json()["usuario"]["id"] == usuario.id
    assert resposta_autenticada.json()["unidades"][0]["slug"] == "bh"


@pytest.mark.django_db
def test_logout_exige_csrf_rotacionado_e_encerra_a_sessao() -> None:
    _criar_usuario()
    cliente = Client(enforce_csrf_checks=True)
    assert _entrar(cliente).status_code == 200

    resposta_sem_csrf = cliente.post(ROTA_SAIR)

    assert resposta_sem_csrf.status_code == 403
    assert resposta_sem_csrf.json()["erro"]["codigo"] == "CSRF_INVALIDO"
    assert "_auth_user_id" in cliente.session

    token_rotacionado = cliente.cookies[settings.CSRF_COOKIE_NAME].value
    resposta = cliente.post(ROTA_SAIR, HTTP_X_CSRFTOKEN=token_rotacionado)

    assert resposta.status_code == 204
    assert "_auth_user_id" not in cliente.session


@pytest.mark.django_db
def test_payload_incompleto_usa_envelope_de_validacao() -> None:
    cliente = Client(enforce_csrf_checks=True)
    token_csrf = _preparar_csrf(cliente)

    resposta = cliente.post(
        ROTA_ENTRAR,
        data=json.dumps({"identificador": "maria"}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_csrf,
        REMOTE_ADDR="198.51.100.20",
    )

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"
    assert resposta.json()["erro"]["mensagem"] == "Dados inválidos."
    assert "senha" in resposta.json()["erro"]["campos"]


@pytest.mark.django_db
def test_json_malformado_usa_envelope_de_validacao_sem_expor_parser() -> None:
    cliente = Client(enforce_csrf_checks=True)
    token_csrf = _preparar_csrf(cliente)

    resposta = cliente.post(
        ROTA_ENTRAR,
        data='{"identificador":',
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_csrf,
        REMOTE_ADDR="198.51.100.21",
    )

    assert resposta.status_code == 400
    assert resposta.json() == {
        "erro": {
            "codigo": "VALIDACAO",
            "mensagem": "Dados inválidos.",
        }
    }


@pytest.mark.django_db
def test_login_limita_tentativas_por_endereco_ip() -> None:
    cliente = Client(enforce_csrf_checks=True)
    token_csrf = _preparar_csrf(cliente)

    respostas = [
        cliente.post(
            ROTA_ENTRAR,
            data=json.dumps(
                {"identificador": "inexistente", "senha": "senha-incorreta"}
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token_csrf,
            REMOTE_ADDR="198.51.100.30",
        )
        for _ in range(6)
    ]

    assert [resposta.status_code for resposta in respostas[:5]] == [401] * 5
    assert respostas[5].status_code == 429
    assert respostas[5].json()["erro"]["codigo"] == "LIMITE_EXCEDIDO"
