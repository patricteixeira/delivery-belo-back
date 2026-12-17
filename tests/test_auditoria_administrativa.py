import pytest
from django.test import Client

from tests.test_api_cardapio_administrativo import (
    _cliente_autenticado,
    _criar_cardapio,
    _criar_operador,
    _obter_token_csrf,
    _requisicao_json,
    _rota,
)
from unidades.models import Unidade

pytestmark = pytest.mark.django_db
ROTA = "/api/administracao/unidades/bh/auditoria/"


@pytest.fixture
def equipe():
    unidade = Unidade.objects.create(nome="BH", slug="bh")
    gerente = _cliente_autenticado(_criar_operador(unidade))
    dona = _cliente_autenticado(_criar_operador(unidade, "admin_geral"))
    return unidade, gerente, dona


def test_exclusao_preserva_conteudo_e_autoria_para_dona(equipe):
    unidade, gerente, dona = equipe
    _, _, _, adicional = _criar_cardapio(unidade)
    codigo = adicional.pk
    assert (
        gerente.delete(
            _rota(unidade, "adicionais", codigo),
            HTTP_X_CSRFTOKEN=_obter_token_csrf(gerente),
        ).status_code
        == 204
    )
    resposta = dona.get(ROTA)
    assert resposta.status_code == 200
    assert "no-store" in resposta["Cache-Control"]
    evento = resposta.json()["eventos"][0]
    assert evento["acao"] == "exclusao"
    assert evento["ator"] == "operador-cardapio-0"
    assert evento["antes"]["nome"] == "Canela"
    assert evento["antes"]["id"] == codigo
    assert evento["depois"] is None
    assert evento["criado_em"]


def test_criacao_edicao_e_configuracao_registram_antes_e_depois(equipe):
    unidade, gerente, dona = equipe
    csrf = _obter_token_csrf(gerente)
    criado = _requisicao_json(
        gerente, "post", _rota(unidade, "categorias"), {"nome": "Nova"}, csrf
    )
    assert criado.status_code == 201
    codigo = criado.json()["id"]
    assert (
        _requisicao_json(
            gerente,
            "patch",
            _rota(unidade, "categorias", codigo),
            {"nome": "Revisada"},
            csrf,
        ).status_code
        == 200
    )
    assert (
        _requisicao_json(
            gerente,
            "patch",
            _rota(unidade, "configuracao-entrega"),
            {"valor_frete": "9.00"},
            csrf,
        ).status_code
        == 200
    )
    resposta = dona.get(ROTA, {"ator": "operador-cardapio-0"})
    assert resposta.status_code == 200
    eventos = resposta.json()["eventos"]
    assert len(eventos) == 3
    assert eventos[0]["depois"]["valor_frete"] == "9.00"
    assert eventos[1]["antes"]["nome"] == "Nova"
    assert eventos[1]["depois"]["nome"] == "Revisada"
    assert eventos[2]["antes"] is None


def test_auditoria_nao_expoe_nem_permite_edicao_a_outros_perfis(equipe):
    unidade, gerente, dona = equipe
    assert Client().get(ROTA).status_code == 401
    assert gerente.get(ROTA).status_code == 403
    atendente = _cliente_autenticado(_criar_operador(unidade, "atendente"))
    assert atendente.get(ROTA).status_code == 403
    assert dona.get(ROTA.replace("/bh/", "/sp/")).status_code in (403, 404)
    for metodo in ("post", "patch", "delete"):
        assert (
            _requisicao_json(
                dona, metodo, ROTA, {}, _obter_token_csrf(dona)
            ).status_code
            == 405
        )


def test_gerencia_consulta_financeiro_e_cardapio_sem_acesso_a_auditoria(
    equipe, monkeypatch
):
    monkeypatch.setattr("financeiro.visoes.consultar_financeiro", lambda **_: {})
    unidade, gerente, _ = equipe
    resposta = gerente.get(
        _rota(unidade, "relatorios/financeiro"),
        {"inicio": "2026-09-01", "fim": "2026-09-02"},
    )
    assert resposta.status_code == 200
    assert gerente.get(_rota(unidade, "cardapio")).status_code == 200
    assert gerente.get(ROTA).status_code == 403


def test_gerencia_bh_nao_estorna_pagamento(equipe):
    from contas.models import Usuario
    from pagamentos.servicos import (
        aprovar_pagamento,
        criar_cobranca_pix,
        solicitar_estorno,
    )
    from pedidos.servicos import PermissaoOperacionalNegada
    from tests.test_pagamentos import criar_pedido_simples

    unidade, _, _ = equipe
    pagamento = aprovar_pagamento(criar_cobranca_pix(criar_pedido_simples(unidade)).id)
    with pytest.raises(PermissaoOperacionalNegada):
        solicitar_estorno(
            pagamento.id, ator=Usuario.objects.get(username="operador-cardapio-0")
        )
    pagamento.refresh_from_db()
    assert pagamento.estado == "aprovado"


def test_falha_na_auditoria_desfaz_exclusao(equipe, monkeypatch):
    unidade, gerente, _ = equipe
    _, _, _, adicional = _criar_cardapio(unidade)

    def falhar(**_):
        raise RuntimeError("Auditoria indisponível")

    monkeypatch.setattr("auditoria.servicos.registrar_evento", falhar)
    with pytest.raises(RuntimeError, match="Auditoria indisponível"):
        gerente.delete(
            _rota(unidade, "adicionais", adicional.id),
            HTTP_X_CSRFTOKEN=_obter_token_csrf(gerente),
        )
    adicional.refresh_from_db()
    assert adicional.nome == "Canela"


def test_auditoria_imutavel_no_orm_e_no_postgres(equipe):
    from django.db import DatabaseError, connection, transaction

    from auditoria.models import EventoAuditoria, RegistroImutavel

    unidade, gerente, _ = equipe
    _requisicao_json(
        gerente,
        "post",
        _rota(unidade, "categorias"),
        {"nome": "Auditada"},
        _obter_token_csrf(gerente),
    )
    registros = EventoAuditoria.objetos.por_unidade(unidade)
    evento = registros.get()
    for operacao in (
        lambda: registros.update(ator="outro"),
        registros.delete,
        evento.save,
        evento.delete,
    ):
        with pytest.raises(RegistroImutavel):
            operacao()
    if connection.vendor == "postgresql":
        for sql in (
            "UPDATE auditoria_eventoauditoria SET ator='outro'",
            "DELETE FROM auditoria_eventoauditoria",
        ):
            with (
                pytest.raises(DatabaseError),
                transaction.atomic(),
                connection.cursor() as cursor,
            ):
                cursor.execute(sql)


def test_requisicao_rejeitada_nao_registra_mudanca(equipe):
    unidade, gerente, dona = equipe
    categoria, *_ = _criar_cardapio(unidade)
    assert (
        gerente.delete(
            _rota(unidade, "categorias", categoria.id),
            HTTP_X_CSRFTOKEN=_obter_token_csrf(gerente),
        ).status_code
        == 409
    )
    assert dona.get(ROTA).json()["eventos"] == []


def test_auditoria_de_pedido_e_link_nao_armazena_credenciais(equipe):
    from pagamentos.servicos import aprovar_pagamento, criar_cobranca_pix
    from tests.test_pagamentos import criar_pedido_simples

    unidade, gerente, dona = equipe
    unidade.aceite_automatico = False
    unidade.impressao_automatica = False
    unidade.save(update_fields=["aceite_automatico", "impressao_automatica"])
    pedido = criar_pedido_simples(unidade)
    aprovar_pagamento(criar_cobranca_pix(pedido).id)
    csrf = _obter_token_csrf(gerente)
    assert (
        _requisicao_json(
            gerente,
            "patch",
            _rota(unidade, f"pedidos/{pedido.id}/estado"),
            {"estado": "em_preparo"},
            csrf,
        ).status_code
        == 200
    )
    link = _requisicao_json(
        gerente, "post", _rota(unidade, f"pedidos/{pedido.id}/link-cliente"), {}, csrf
    )
    assert link.status_code == 201
    eventos = dona.get(ROTA).json()["eventos"]
    assert eventos[0]["acao"] == "emissao_link"
    assert eventos[1]["antes"]["estado"] == "confirmado"
    assert eventos[1]["depois"]["estado"] == "em_preparo"
    assert pedido.codigo_publico not in str(eventos)
    assert link.json()["caminho"] not in str(eventos)


def test_filtros_e_paginacao_da_auditoria(equipe):
    unidade, gerente, dona = equipe
    csrf = _obter_token_csrf(gerente)
    for indice in range(26):
        assert (
            _requisicao_json(
                gerente,
                "post",
                _rota(unidade, "categorias"),
                {"nome": f"Teste {indice}"},
                csrf,
            ).status_code
            == 201
        )
    primeira = dona.get(ROTA).json()
    assert primeira["paginacao"] == {"pagina": 1, "paginas": 2, "total": 26}
    assert len(primeira["eventos"]) == 25
    assert len(dona.get(ROTA, {"pagina": 2}).json()["eventos"]) == 1
    assert dona.get(ROTA, {"acao": "exclusao"}).json()["eventos"] == []
    assert dona.get(ROTA, {"ator": "inexistente"}).json()["eventos"] == []
    assert dona.get(ROTA, {"pagina": 3}).status_code == 400
    assert (
        dona.get(ROTA, {"inicio": "2026-10-01", "fim": "2026-01-01"}).status_code == 400
    )


def test_estorno_da_administracao_e_auditado_uma_vez(equipe):
    from contas.models import Usuario
    from pagamentos.servicos import (
        aprovar_pagamento,
        criar_cobranca_pix,
        solicitar_estorno,
    )
    from tests.test_pagamentos import criar_pedido_simples

    unidade, _, dona = equipe
    pagamento = aprovar_pagamento(criar_cobranca_pix(criar_pedido_simples(unidade)).id)
    ator = Usuario.objects.get(username="operador-cardapio-1")
    solicitar_estorno(pagamento.id, ator=ator)
    solicitar_estorno(pagamento.id, ator=ator)
    eventos = dona.get(ROTA).json()["eventos"]
    assert len(eventos) == 1
    assert eventos[0]["acao"] == "estorno"
    assert eventos[0]["antes"]["estado"] == "aprovado"
    assert eventos[0]["depois"]["estado"] == "estornado"
