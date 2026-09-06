import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/preparar_ambiente_local.py"


def preparar(projeto, segredos, *opcoes):
    return subprocess.run(
        [
            sys.executable,
            "-S",  # O gerador precisa funcionar sem Django, Celery ou site-packages.
            str(SCRIPT),
            "--projeto",
            str(projeto),
            "--diretorio-segredos",
            str(segredos),
            *opcoes,
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def ler_ambiente(projeto):
    return dict(
        linha.split("=", 1)
        for linha in (projeto / ".env").read_text().splitlines()
        if linha and not linha.startswith("#")
    )


def test_instalacoes_recebem_segredos_distintos_fora_do_codigo(tmp_path):
    ambientes = []
    for nome in ("primeiro", "segundo"):
        projeto = tmp_path / nome
        projeto.mkdir()
        resultado = preparar(projeto, tmp_path / "segredos" / nome)
        assert resultado.returncode == 0, resultado.stderr
        ambiente = ler_ambiente(projeto)
        ambientes.append(ambiente)
        arquivo_admin = Path(ambiente["ARQUIVO_SENHA_POSTGRES_ADMIN"])
        assert not arquivo_admin.is_relative_to(projeto)
        senha_admin = arquivo_admin.read_text().strip()
        for nome_segredo in (
            "SECRET_KEY",
            "SEGREDO_WEBHOOK_PAGAMENTOS",
            "POSTGRES_PASSWORD",
        ):
            valor = ambiente[nome_segredo]
            assert len(valor) >= 48
            assert valor not in resultado.stdout + resultado.stderr
            assert valor != senha_admin
        assert senha_admin not in (projeto / ".env").read_text()
        assert senha_admin not in resultado.stdout + resultado.stderr
        assert "belocafe_aplicacao:" in ambiente["DATABASE_URL"]
    for nome in ("SECRET_KEY", "SEGREDO_WEBHOOK_PAGAMENTOS", "POSTGRES_PASSWORD"):
        assert ambientes[0][nome] != ambientes[1][nome]


def test_reexecucao_preserva_segredos_e_rotacao_explicita_troca_todos(tmp_path):
    projeto = tmp_path / "projeto"
    projeto.mkdir()
    segredos = tmp_path / "segredos"
    assert preparar(projeto, segredos).returncode == 0
    inicial = ler_ambiente(projeto)
    arquivo_admin = Path(inicial["ARQUIVO_SENHA_POSTGRES_ADMIN"])
    senha_admin = arquivo_admin.read_text()
    with (projeto / ".env").open("a") as arquivo:
        arquivo.write("PIX_TTL_SEGUNDOS=900\n")
    assert preparar(projeto, segredos).returncode == 0
    preservado = ler_ambiente(projeto)
    assert preservado == {**inicial, "PIX_TTL_SEGUNDOS": "900"}
    assert arquivo_admin.read_text() == senha_admin
    assert preparar(projeto, segredos, "--rotacionar").returncode == 0
    rotacionado = ler_ambiente(projeto)
    for nome in ("SECRET_KEY", "SEGREDO_WEBHOOK_PAGAMENTOS", "POSTGRES_PASSWORD"):
        assert rotacionado[nome] != inicial[nome]
    assert arquivo_admin.read_text() != senha_admin
    assert rotacionado["PIX_TTL_SEGUNDOS"] == "900"


def test_segredo_admin_nao_pode_ficar_no_projeto(tmp_path):
    resultado = preparar(tmp_path, tmp_path / "segredos")
    assert resultado.returncode != 0
    assert "fora do projeto" in resultado.stderr
    assert not (tmp_path / ".env").exists()


def test_arquivo_legado_exige_rotacao_explicita(tmp_path):
    projeto = tmp_path / "projeto"
    projeto.mkdir()
    arquivo = projeto / ".env"
    # Valores públicos antigos, usados para provar que o gerador os recusa.
    conteudo = (
        "POSTGRES_PASSWORD=belocafe\n"
        "SECRET_KEY=troque-esta-chave-no-seu-ambiente\n"  # pragma: allowlist secret
    )
    arquivo.write_text(conteudo)
    resultado = preparar(projeto, tmp_path / "segredos")
    assert resultado.returncode != 0
    assert "--rotacionar" in resultado.stderr
    assert arquivo.read_text() == conteudo
    assert preparar(projeto, tmp_path / "segredos", "--rotacionar").returncode == 0
