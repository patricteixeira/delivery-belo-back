import os
import secrets
import subprocess
import sys

import pytest


def executar_inicializacao(alteracoes):
    ambiente = os.environ.copy()
    ambiente.update(
        DJANGO_SETTINGS_MODULE="config.settings.desenvolvimento",
        SECRET_KEY=secrets.token_urlsafe(48),
        SEGREDO_WEBHOOK_PAGAMENTOS=secrets.token_urlsafe(48),
        DATABASE_URL=(
            "postgresql://belocafe_aplicacao:"
            + secrets.token_urlsafe(48)
            + "@localhost:5432/belocafe"
        ),
        GATEWAY_PIX="falso",
    )
    for nome, valor in alteracoes.items():
        if valor is None:
            ambiente.pop(nome, None)
        else:
            ambiente[nome] = valor
    # O teste configura uma instalação isolada, sem herdar o .env da máquina.
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import environ; environ.Env.read_env = lambda *a, **k: None; "
            "import django; django.setup()",
        ],
        env=ambiente,
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.mark.parametrize("nome", ["SECRET_KEY", "SEGREDO_WEBHOOK_PAGAMENTOS"])
def test_desenvolvimento_nao_inicia_sem_segredo(nome):
    resultado = executar_inicializacao({nome: None})
    assert resultado.returncode != 0
    assert nome in resultado.stderr


@pytest.mark.parametrize(
    ("nome", "valor"),
    [
        ("SECRET_KEY", "chave_publica_exclusiva_do_desenvolvimento_local"),
        ("SECRET_KEY", "chave-insegura-exclusiva-do-desenvolvimento-local"),
        ("SECRET_KEY", "troque-esta-chave-no-seu-ambiente"),
        ("SEGREDO_WEBHOOK_PAGAMENTOS", "segredo-local-de-desenvolvimento"),
        ("SEGREDO_WEBHOOK_PAGAMENTOS", "defina-um-segredo-local"),
        ("SEGREDO_WEBHOOK_PAGAMENTOS", " " * 64),
    ],
)
def test_desenvolvimento_recusa_valores_publicos_e_vazios(nome, valor):
    resultado = executar_inicializacao({nome: valor})
    assert resultado.returncode != 0
    assert nome in resultado.stderr
    if valor.strip():
        assert valor not in resultado.stderr


@pytest.mark.parametrize("senha", ["belocafe", "defina-uma-senha-local", ""])
def test_desenvolvimento_recusa_senha_publica_do_banco(senha):
    resultado = executar_inicializacao(
        {"DATABASE_URL": f"postgresql://belocafe_aplicacao:{senha}@localhost/belocafe"}
    )
    assert resultado.returncode != 0
    assert "DATABASE_URL" in resultado.stderr


def test_desenvolvimento_nao_usa_conta_administrativa_do_banco():
    senha = secrets.token_urlsafe(48)
    resultado = executar_inicializacao(
        {"DATABASE_URL": f"postgresql://belocafe:{senha}@localhost/belocafe"}
    )
    assert resultado.returncode != 0
    assert "belocafe_aplicacao" in resultado.stderr
    assert senha not in resultado.stderr


def test_desenvolvimento_inicia_com_segredos_proprios():
    resultado = executar_inicializacao({})
    assert resultado.returncode == 0, resultado.stderr
