"""Gera segredos locais sem dependências externas e sem exibi-los no terminal."""
# ruff: noqa: E402

import argparse
import hashlib
import os
import secrets
import sys
from pathlib import Path
from urllib.parse import quote

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from scripts.segredos_locais import validar_segredo


def ler_ambiente(arquivo: Path) -> dict[str, str]:
    return dict(
        linha.split("=", 1)
        for linha in arquivo.read_text(encoding="utf-8").splitlines()
        if linha and not linha.startswith("#") and "=" in linha
    )


def gravar_privado(arquivo: Path, conteudo: str) -> None:
    temporario = arquivo.with_suffix(".tmp")
    descritor = os.open(temporario, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descritor, "w", encoding="utf-8", newline="\n") as destino:
        destino.write(conteudo)
    temporario.replace(arquivo)
    arquivo.chmod(0o600)


def preparar(projeto: Path, diretorio_segredos: Path, *, rotacionar: bool) -> None:
    projeto = projeto.resolve()
    diretorio_segredos = diretorio_segredos.resolve()
    if diretorio_segredos.is_relative_to(projeto):
        raise ValueError("O segredo administrativo deve ficar fora do projeto.")
    arquivo_ambiente = projeto / ".env"
    ambiente = ler_ambiente(arquivo_ambiente) if arquivo_ambiente.exists() else {}
    nomes = ("SECRET_KEY", "SEGREDO_WEBHOOK_PAGAMENTOS", "POSTGRES_PASSWORD")
    if ambiente and not rotacionar:
        for nome in nomes:
            validar_segredo(nome, ambiente.get(nome, ""))
        arquivo_admin = Path(ambiente.get("ARQUIVO_SENHA_POSTGRES_ADMIN", ""))
        if not arquivo_admin.is_file() or arquivo_admin.resolve().is_relative_to(
            projeto
        ):
            raise ValueError("Segredo administrativo inválido; use --rotacionar.")
        validar_segredo("Senha administrativa", arquivo_admin.read_text().strip())
        print("Configuração existente preservada.")
        return

    diretorio_segredos.mkdir(parents=True, exist_ok=True, mode=0o700)
    arquivo_admin = diretorio_segredos / "postgres_admin"
    gravar_privado(arquivo_admin, secrets.token_urlsafe(48) + "\n")
    ambiente.update({nome: secrets.token_urlsafe(48) for nome in nomes})
    ambiente.update(
        {
            "ARQUIVO_SENHA_POSTGRES_ADMIN": arquivo_admin.as_posix(),
            "DATABASE_URL": (
                "postgresql://belocafe_aplicacao:"
                f"{quote(ambiente['POSTGRES_PASSWORD'], safe='')}@banco:5432/belocafe"
            ),
        }
    )
    ambiente.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desenvolvimento")
    ambiente.setdefault("REDIS_URL", "redis://redis:6379/0")
    ambiente.setdefault("GATEWAY_PIX", "falso")
    gravar_privado(
        arquivo_ambiente,
        "# Segredos locais: não versionar nem compartilhar este arquivo.\n"
        + "".join(f"{nome}={valor}\n" for nome, valor in ambiente.items()),
    )
    print(
        "Segredos locais preparados. Aplique o provisionamento do banco "
        "antes de iniciar os serviços."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projeto", type=Path, default=RAIZ)
    parser.add_argument("--diretorio-segredos", type=Path)
    parser.add_argument("--rotacionar", action="store_true")
    argumentos = parser.parse_args()
    identificador = hashlib.sha256(
        str(argumentos.projeto.resolve()).encode()
    ).hexdigest()[:16]
    diretorio = (
        argumentos.diretorio_segredos or Path.home() / ".belo-cafe" / identificador
    )
    try:
        preparar(argumentos.projeto, diretorio, rotacionar=argumentos.rotacionar)
    except (ValueError, OSError) as erro:
        parser.exit(1, f"Não foi possível preparar o ambiente: {erro}\n")


if __name__ == "__main__":
    main()
