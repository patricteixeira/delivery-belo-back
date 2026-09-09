"""Integração real, executada apenas no ambiente de provisionamento ou no CI."""

import os
import secrets
import uuid

import psycopg
import pytest
from psycopg import sql


@pytest.fixture
def banco_provisionamento():
    endereco = os.environ.get("PROVISIONAMENTO_DATABASE_URL")
    if not endereco:
        pytest.skip("Requer conexão administrativa isolada de provisionamento.")
    sufixo = uuid.uuid4().hex[:12]
    nome_banco = f"validacao_seguranca_{sufixo}"
    administrador = f"administrador_{sufixo}"
    aplicacao = f"aplicacao_{sufixo}"
    with psycopg.connect(endereco, autocommit=True) as controle:
        controle.execute(
            sql.SQL("CREATE ROLE {} LOGIN SUPERUSER").format(
                sql.Identifier(administrador)
            )
        )
        try:
            controle.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(nome_banco), sql.Identifier(administrador)
                )
            )
            with psycopg.connect(
                endereco, dbname=nome_banco, autocommit=True
            ) as conexao:
                conexao.execute(
                    sql.SQL("SET ROLE {}").format(sql.Identifier(administrador))
                )
                conexao.execute(
                    "CREATE TABLE registro (id serial PRIMARY KEY, texto text)"
                )
                conexao.execute(
                    "INSERT INTO registro (texto) VALUES ('dado preservado')"
                )
                yield conexao, administrador, aplicacao
        finally:
            controle.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(nome_banco)
                )
            )
            for nome in (aplicacao, administrador):
                controle.execute(
                    sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(nome))
                )


def test_rotacao_preserva_dados_e_restringe_aplicacao(banco_provisionamento):
    from scripts.preparar_banco_local import preparar_banco

    conexao, administrador, aplicacao = banco_provisionamento
    senha_admin = secrets.token_urlsafe(48)
    senha_aplicacao = secrets.token_urlsafe(48)
    for _ in range(2):
        preparar_banco(conexao, administrador, senha_admin, aplicacao, senha_aplicacao)
    assert conexao.execute("SELECT texto FROM registro").fetchall() == [
        ("dado preservado",)
    ]
    assert conexao.execute(
        "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
        "FROM pg_roles WHERE rolname = %s",
        (aplicacao,),
    ).fetchone() == (False, False, False, False, False)
    for usuario in (administrador, aplicacao):
        verificador = conexao.execute(
            "SELECT rolpassword FROM pg_authid WHERE rolname = %s", (usuario,)
        ).fetchone()[0]
        assert verificador.startswith("SCRAM-SHA-256$")
    conexao.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(aplicacao)))
    conexao.execute("INSERT INTO registro (texto) VALUES ('gravado pela aplicacao')")
    conexao.execute("ALTER TABLE registro ADD COLUMN ativo boolean DEFAULT true")
    conexao.execute("CREATE TABLE nova_migracao (id bigint)")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conexao.execute("CREATE ROLE papel_nao_autorizado")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conexao.execute("CREATE DATABASE banco_nao_autorizado")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conexao.execute("SELECT rolpassword FROM pg_authid")


def test_provisionamento_remove_privilegios_e_vinculos_anteriores(
    banco_provisionamento,
):
    from scripts.preparar_banco_local import preparar_banco

    conexao, administrador, aplicacao = banco_provisionamento
    conexao.execute(
        sql.SQL("CREATE ROLE {} LOGIN SUPERUSER CREATEDB CREATEROLE").format(
            sql.Identifier(aplicacao)
        )
    )
    conexao.execute(
        sql.SQL("GRANT {} TO {}").format(
            sql.Identifier(administrador), sql.Identifier(aplicacao)
        )
    )
    preparar_banco(
        conexao,
        administrador,
        secrets.token_urlsafe(48),
        aplicacao,
        secrets.token_urlsafe(48),
    )
    assert conexao.execute(
        "SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = %s",
        (aplicacao,),
    ).fetchone() == (False, False, False)
    assert (
        conexao.execute(
            "SELECT 1 FROM pg_auth_members WHERE member = "
            "(SELECT oid FROM pg_roles WHERE rolname = %s)",
            (aplicacao,),
        ).fetchall()
        == []
    )
