import os
import subprocess
import sys


def executar_verificacao_producao(
    variaveis_adicionais: dict[str, str],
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

    return subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy"],
        capture_output=True,
        check=False,
        env=ambiente,
        text=True,
    )


def test_producao_recusa_iniciar_sem_chave_secreta() -> None:
    resultado = executar_verificacao_producao({})

    assert resultado.returncode != 0
    assert "SECRET_KEY" in resultado.stderr


def test_producao_atende_verificacoes_de_seguranca_do_django() -> None:
    resultado = executar_verificacao_producao(
        {
            "SECRET_KEY": (
                "chave-publica-exclusiva-do-teste-de-configuracao-com-mais-de-50-caracteres"
            )
        }
    )

    assert resultado.returncode == 0, resultado.stderr
