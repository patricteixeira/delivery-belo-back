import os
import secrets
import subprocess
import sys

import pytest


def executar_verificacao_producao(
    variaveis_adicionais: dict[str, str],
    *,
    comando: list[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    ambiente = os.environ.copy()
    ambiente.pop("SECRET_KEY", None)
    ambiente.update(
        {
            "ALLOWED_HOSTS": "api.exemplo.com.br",
            "DJANGO_SETTINGS_MODULE": "config.settings.producao",
            **variaveis_adicionais,
        }
    )

    programa = (
        comando[1]
        if comando
        else "from django.core.management import execute_from_command_line; "
        "execute_from_command_line(['manage.py', 'check', '--deploy'])"
    )
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import environ; environ.Env.read_env = lambda *a, **k: None; " + programa,
        ],
        capture_output=True,
        check=False,
        env=ambiente,
        text=True,
    )


def test_logs_http_de_producao_omitem_parametros_e_conteudo_de_excecoes():
    programa = """
import logging
from django.conf import settings
from django.utils.log import configure_logging
configure_logging(settings.LOGGING_CONFIG, settings.LOGGING)
try:
    raise ValueError('contato-sigiloso')
except ValueError:
    for nome in ('django.request', 'django.security.csrf', 'django.server'):
        logging.getLogger(nome).error(
            'GET %s', '/api/pedidos/segredo-do-pedido/?chave=token-privado',
            extra={'status_code': 403}, exc_info=True,
        )
"""
    resultado = executar_verificacao_producao(
        {"SECRET_KEY": secrets.token_urlsafe(48)}, comando=["-c", programa]
    )
    assert resultado.returncode == 0, resultado.stderr
    registros = resultado.stderr + resultado.stdout
    for proibido in ("contato-sigiloso", "segredo-do-pedido", "token-privado"):
        assert proibido not in registros
    assert registros.count("status=403") == 3
    for nome in (
        "django.request",
        "django.security.csrf",
        "django.server",
        "ValueError",
    ):
        assert nome in registros


def test_producao_recusa_iniciar_sem_chave_secreta() -> None:
    resultado = executar_verificacao_producao({})

    assert resultado.returncode != 0
    assert "SECRET_KEY" in resultado.stderr


def test_producao_usa_o_volume_de_estaticos():
    resultado = executar_verificacao_producao(
        {
            "SECRET_KEY": secrets.token_urlsafe(48),
            "STATIC_ROOT": "/aplicacao/estaticos",
        },
        comando=[
            "-c",
            "from django.conf import settings; "
            "assert settings.STATIC_ROOT == '/aplicacao/estaticos'",
        ],
    )
    assert resultado.returncode == 0, resultado.stderr


def test_producao_atende_verificacoes_de_seguranca_do_django() -> None:
    resultado = executar_verificacao_producao(
        {
            "SECRET_KEY": (
                "chave-publica-exclusiva-do-teste-de-configuracao-com-mais-de-50-caracteres"
            )
        },
        # As flags de segurança são verificadas isoladamente. A inicialização
        # completa permanece bloqueada até existir provedor real, testada abaixo.
        comando=[
            "-c",
            "from django.core.checks import Tags, run_checks; "
            "erros = run_checks(tags=[Tags.security], include_deployment_checks=True); "
            "print(erros); raise SystemExit(bool(erros))",
        ],
    )

    assert resultado.returncode == 0, resultado.stderr


@pytest.mark.parametrize("gateway", ["", "falso", "inexistente"])
def test_producao_nao_inicia_sem_provedor_real(gateway):
    resultado = executar_verificacao_producao(
        {
            "SECRET_KEY": (
                "chave-publica-exclusiva-do-teste-de-configuracao-com-mais-de-50-caracteres"
            ),
            "GATEWAY_PIX": gateway,
            "SEGREDO_WEBHOOK_PAGAMENTOS": "segredo-publico-de-teste",
        }
    )

    assert resultado.returncode != 0
    assert "GATEWAY_PIX" in resultado.stderr


def test_producao_recusa_pagbank_sandbox():
    resultado = executar_verificacao_producao(
        {
            "SECRET_KEY": secrets.token_urlsafe(48),
            "GATEWAY_PIX": "pagbank",
            "PAGBANK_AMBIENTE": "sandbox",
            "PAGBANK_TOKEN": "token-de-teste",
            "PAGBANK_URL_WEBHOOK": "https://api.exemplo.com.br/api/webhooks/pagamentos/",
            "PAGBANK_CHAVE_PUBLICA_CARTAO": "chave-de-teste",
        },
    )
    assert resultado.returncode != 0
    assert "PagBank" in resultado.stderr
