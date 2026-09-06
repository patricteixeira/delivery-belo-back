"""Provisiona o banco local pelo socket administrativo, preservando o volume."""

import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.segredos_locais import validar_segredo


def alterar_senha(conexao, usuario, senha):
    # O texto puro não entra na instrução SQL nem no log do PostgreSQL.
    verificador = conexao.pgconn.encrypt_password(
        senha.encode(), usuario.encode(), b"scram-sha-256"
    ).decode()
    conexao.execute(
        sql.SQL("ALTER ROLE {} PASSWORD {}").format(
            sql.Identifier(usuario), sql.Literal(verificador)
        )
    )


def transferir_objetos(conexao, administrador, aplicacao):
    objetos = conexao.execute(
        "SELECT c.relname, c.relkind FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'S', 'v', 'm') "
        "AND c.relowner = (SELECT oid FROM pg_roles WHERE rolname = %s) "
        "AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid "
        "AND d.classid = 'pg_class'::regclass AND d.deptype = 'e') "
        "ORDER BY c.relkind = 'S'",
        (administrador,),
    ).fetchall()
    tipos = {
        "r": "TABLE",
        "p": "TABLE",
        "S": "SEQUENCE",
        "v": "VIEW",
        "m": "MATERIALIZED VIEW",
    }
    for nome, tipo in objetos:
        conexao.execute(
            sql.SQL("ALTER {} {} OWNER TO {}").format(
                sql.SQL(tipos[tipo]),
                sql.Identifier("public", nome),
                sql.Identifier(aplicacao),
            )
        )


def preparar_banco(conexao, administrador, senha_admin, aplicacao, senha_aplicacao):
    validar_segredo("Senha administrativa", senha_admin)
    validar_segredo("POSTGRES_PASSWORD", senha_aplicacao)
    with conexao.transaction():
        if not conexao.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (aplicacao,)
        ).fetchone():
            conexao.execute(
                sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(aplicacao))
            )
        conexao.execute(
            sql.SQL(
                "ALTER ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOREPLICATION NOBYPASSRLS"
            ).format(sql.Identifier(aplicacao))
        )
        vinculos = conexao.execute(
            "SELECT r.rolname FROM pg_auth_members m "
            "JOIN pg_roles r ON r.oid = m.roleid "
            "WHERE m.member = (SELECT oid FROM pg_roles WHERE rolname = %s)",
            (aplicacao,),
        ).fetchall()
        for (papel,) in vinculos:
            conexao.execute(
                sql.SQL("REVOKE {} FROM {}").format(
                    sql.Identifier(papel), sql.Identifier(aplicacao)
                )
            )
        alterar_senha(conexao, administrador, senha_admin)
        alterar_senha(conexao, aplicacao, senha_aplicacao)
        conexao.execute(
            sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO {}").format(
                sql.Identifier(conexao.info.dbname), sql.Identifier(aplicacao)
            )
        )
        conexao.execute(
            sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(
                sql.Identifier(aplicacao)
            )
        )
        transferir_objetos(conexao, administrador, aplicacao)


def preparar_banco_testes(conexao, aplicacao):
    # pytest --reuse-db usa este banco sem conceder CREATEDB à aplicação.
    nome = "test_belocafe"
    if not conexao.execute(
        "SELECT 1 FROM pg_database WHERE datname = %s", (nome,)
    ).fetchone():
        conexao.execute(
            sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(nome), sql.Identifier(aplicacao)
            )
        )


def main():
    senha_admin = Path("/run/secrets/postgres_admin").read_text().strip()
    senha_aplicacao = os.environ["POSTGRES_PASSWORD"]
    try:
        with psycopg.connect(
            host="/var/run/postgresql",
            dbname="belocafe",
            user="belocafe",
            autocommit=True,
        ) as conexao:
            preparar_banco(
                conexao, "belocafe", senha_admin, "belocafe_aplicacao", senha_aplicacao
            )
            preparar_banco_testes(conexao, "belocafe_aplicacao")
    except psycopg.Error as erro:
        raise SystemExit(
            f"Provisionamento não concluído (SQLSTATE {erro.sqlstate}). "
            "Serviços devem permanecer parados."
        ) from None
    print(
        "Banco provisionado: credenciais rotacionadas, dados preservados "
        "e aplicação sem privilégios administrativos."
    )


if __name__ == "__main__":
    main()
