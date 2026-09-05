import os
import subprocess
import sys

from django.conf import settings


def test_pytest_usa_configuracao_de_teste_mesmo_dentro_da_api():
    assert settings.SETTINGS_MODULE == "config.settings.teste"
    assert settings.CELERY_TASK_ALWAYS_EAGER is True


def test_worker_descobre_tarefas_sem_importacao_manual():
    ambiente = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.teste"}
    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            "import django; django.setup(); "
            "from config.celery import app; app.loader.import_default_modules(); "
            "print(sorted(app.tasks))",
        ],
        env=ambiente,
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == 0, resultado.stderr
    for nome in (
        "processar_evento_pagamento",
        "expirar_pagamentos_pendentes",
        "verificar_pagamentos_pendentes",
        "executar_estorno",
    ):
        assert f"pagamentos.tarefas.{nome}" in resultado.stdout


def test_beat_tem_expiracao_minutal_e_verificacao_a_cada_cinco_minutos():
    tarefas = {
        registro["task"]: registro["schedule"]
        for registro in settings.CELERY_BEAT_SCHEDULE.values()
    }
    assert tarefas["pagamentos.tarefas.expirar_pagamentos_pendentes"] == 60.0
    assert tarefas["pagamentos.tarefas.verificar_pagamentos_pendentes"] == 300.0
