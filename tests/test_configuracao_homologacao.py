"""Homologação usa segurança de produção e um provedor explicitamente simulado."""

import json
import os
import subprocess
import sys

import pytest


def executar_homologacao(**variaveis):
    ambiente = os.environ.copy()
    ambiente.update(
        DJANGO_SETTINGS_MODULE="config.settings.homologacao",
        SECRET_KEY=(
            "chave-publica-apenas-para-verificar-configuracao-mais-de-50-caracteres"
        ),
        ALLOWED_HOSTS="testes.exemplo.com.br",
        DATABASE_URL="postgresql://aplicacao@postgres/belo",
        REDIS_URL="redis://redis:6379/0",
        CACHE_URL="redis://redis:6379/1",
        GATEWAY_PIX="falso",
        SEGREDO_WEBHOOK_PAGAMENTOS="segredo-publico-de-teste-com-mais-de-trinta-e-dois-caracteres",
    )
    ambiente.update(variaveis)
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import environ; environ.Env.read_env = lambda *a, **k: None; "
            "import django; django.setup(); "
            "from django.conf import settings; "
            "from pagamentos.gateway import obter_gateway; "
            "from django.core.checks import Tags, run_checks; "
            "import json; "
            "print(json.dumps({'debug': settings.DEBUG, "
            "'cookie_seguro': settings.SESSION_COOKIE_SECURE, "
            "'csrf_seguro': settings.CSRF_COOKIE_SECURE, "
            "'ssl': settings.SECURE_SSL_REDIRECT, "
            "'gateway': type(obter_gateway()).__name__, "
            "'cache': settings.CACHES['default']['BACKEND'], "
            "'avisos': [str(e) for e in run_checks(tags=[Tags.security], "
            "include_deployment_checks=True)]}))",
        ],
        env=ambiente,
        capture_output=True,
        text=True,
        check=False,
    )


def test_homologacao_inicia_segura_com_gateway_simulado_e_cache_compartilhado():
    resultado = executar_homologacao()
    assert resultado.returncode == 0, resultado.stderr
    configuracao = json.loads(resultado.stdout)
    assert configuracao == {
        "debug": False,
        "cookie_seguro": True,
        "csrf_seguro": True,
        "ssl": True,
        "gateway": "GatewayPixFalso",
        "cache": "django.core.cache.backends.redis.RedisCache",
        "avisos": [],
    }


@pytest.mark.parametrize(
    ("variaveis", "mensagem"),
    [
        ({"SECRET_KEY": ""}, "SECRET_KEY"),
        ({"SECRET_KEY": "curta"}, "SECRET_KEY"),  # pragma: allowlist secret
        ({"ALLOWED_HOSTS": "*"}, "ALLOWED_HOSTS"),
        ({"GATEWAY_PIX": "real"}, "GATEWAY_PIX"),
        ({"SEGREDO_WEBHOOK_PAGAMENTOS": ""}, "SEGREDO_WEBHOOK_PAGAMENTOS"),
        ({"CACHE_URL": ""}, "CACHE_URL"),
    ],
)
def test_homologacao_recusa_configuracao_insegura(variaveis, mensagem):
    resultado = executar_homologacao(**variaveis)
    assert resultado.returncode != 0
    assert mensagem in resultado.stderr
