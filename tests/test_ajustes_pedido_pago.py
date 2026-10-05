from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4

import pytest
from django.utils import timezone

from cardapio.models import Produto
from financeiro.servicos import consultar_financeiro
from pagamentos.servicos import aprovar_pagamento, criar_cobranca_pix
from pedidos.models import ItemPedido
from tests.test_api_cardapio_administrativo import (
    _cliente_autenticado,
    _criar_cardapio,
    _criar_operador,
    _obter_token_csrf,
    _requisicao_json,
)
from tests.test_pagamentos import criar_pedido_simples
from unidades.models import Unidade

pytestmark = pytest.mark.django_db


@pytest.fixture
def contexto():
    unidade = Unidade.objects.create(slug="bh", nome="BH")
    categoria, produto, _, _ = _criar_cardapio(unidade)
    substituto = Produto.objetos.por_unidade(unidade).create(
        unidade=unidade,
        categoria=categoria,
        nome="Café coado",
        preco="8.50",
    )
    pedido = criar_pedido_simples(unidade, "17.00")
    itens = [
        ItemPedido.objects.create(
            pedido=pedido,
            produto=produto,
            nome_snapshot=produto.nome,
            categoria_nome_snapshot=categoria.nome,
            preco_unitario_snapshot="8.50",
            quantidade=1,
        )
        for _ in range(2)
    ]
    pagamento = aprovar_pagamento(criar_cobranca_pix(pedido).id)
    cliente = _cliente_autenticado(_criar_operador(unidade))
    token = _obter_token_csrf(cliente)
    return unidade, pedido, itens, pagamento, substituto, cliente, token


def ajustar(contexto, **dados):
    _, pedido, itens, _, substituto, cliente, token = contexto
    entrada = {
        "tipo": "troca",
        "produto_id": substituto.id,
        "adicionais_ids": [],
        "motivo": "Produto acabou; troca combinada por telefone",
        "contato_confirmado": True,
        "chave": str(uuid4()),
        **dados,
    }
    return _requisicao_json(
        cliente,
        "post",
        f"/api/administracao/unidades/bh/pedidos/{pedido.id}/itens/{itens[0].id}/ajustar/",
        entrada,
        token,
    )


def test_troca_preserva_compra_original_e_congela_substituto(contexto):
    chave = str(uuid4())
    resposta = ajustar(contexto, chave=chave)
    assert resposta.status_code == 200
    assert resposta.json()["itens"][0]["nome"] == "Café coado"
    assert resposta.json()["itens"][0]["ajuste"]["nome_original"] == "Espresso"
    assert ajustar(contexto, chave=chave).status_code == 200
    unidade, pedido, itens, _, substituto, _, _ = contexto
    itens[0].refresh_from_db()
    pedido.refresh_from_db()
    assert itens[0].nome_snapshot == "Espresso"
    assert pedido.total == Decimal("17.00")
    substituto.nome = "Outro nome"
    substituto.preco = "99.00"
    substituto.save()
    assert pedido.eventos.filter(tipo="item_trocado").count() == 1
    assert ajustar(contexto, chave=chave).json()["itens"][0]["nome"] == "Café coado"
    assert ItemPedido.objects.filter(pedido__unidade=unidade).count() == 2


@pytest.mark.parametrize(
    "dados",
    [
        {"contato_confirmado": False},
        {"motivo": " "},
        {"produto_id": 999999},
    ],
)
def test_troca_exige_contato_motivo_e_item_disponivel(contexto, dados):
    assert ajustar(contexto, **dados).status_code == 400
    assert not contexto[1].eventos.filter(tipo="item_trocado").exists()


def test_troca_nao_cobra_diferenca_implicitamente(contexto):
    substituto = contexto[4]
    substituto.preco = "9.00"
    substituto.save()
    assert ajustar(contexto).status_code == 400


def test_atendente_nao_ajusta_e_pedido_concluido_nao_e_reescrito(contexto):
    unidade, pedido, _, _, _, cliente, _ = contexto
    cliente.force_login(_criar_operador(unidade, "atendente"))
    assert ajustar(contexto).status_code == 403
    cliente.force_login(_criar_operador(unidade))
    pedido.estado = "concluido"
    pedido.save()
    assert ajustar(contexto).status_code == 409


def test_devolucao_parcial_pix_e_idempotente_e_revisa_financeiro(contexto, monkeypatch):
    resposta = ajustar(contexto, tipo="devolucao", produto_id=None)
    assert resposta.status_code == 200
    assert resposta.json()["itens"][0]["ajuste"]["tipo"] == "devolucao"
    from pagamentos.models import DevolucaoPix
    from pagamentos.servicos_devolucoes import executar_devolucao_pix

    unidade, pedido, _, pagamento, _, _, _ = contexto
    devolucao = DevolucaoPix.objetos.por_unidade(unidade).get()
    assert devolucao.valor == Decimal("8.50")
    gateway = Mock()
    gateway.devolver_pix.return_value = "pix-devolvido-teste"
    monkeypatch.setattr("pagamentos.servicos_devolucoes.obter_gateway", lambda: gateway)
    executar_devolucao_pix(devolucao.id)
    executar_devolucao_pix(devolucao.id)
    gateway.devolver_pix.assert_called_once_with(
        pagamento.identificador_gateway,
        Decimal("8.50"),
        chave_idempotencia=str(devolucao.chave),
    )
    pagamento.refresh_from_db()
    assert pagamento.estado == "aprovado"
    assert pagamento.valor_devolvido == Decimal("8.50")
    dia = timezone.localdate(pagamento.aprovado_em)
    resumo = consultar_financeiro(unidade=unidade, inicio=dia, fim=dia)["resumo"]
    assert resumo["faturamento_confirmado"] == "8.50"
    assert resumo["valor_estornado"] == "8.50"
    assert resumo["devolucoes_parciais"] == "8.50"
    assert Decimal(resumo["subtotal_itens"]) - Decimal(resumo["descontos"]) + Decimal(
        resumo["taxas_entrega"]
    ) - Decimal(resumo["devolucoes_parciais"]) == Decimal(
        resumo["faturamento_confirmado"]
    )
    pedido.refresh_from_db()
    assert pedido.total == Decimal("17.00")


def test_falha_pix_nao_declara_devolucao_realizada_e_repete_mesma_chave(
    contexto, monkeypatch
):
    assert ajustar(contexto, tipo="devolucao", produto_id=None).status_code == 200
    from pagamentos.models import DevolucaoPix
    from pagamentos.servicos_devolucoes import executar_devolucao_pix

    devolucao = DevolucaoPix.objetos.por_unidade(contexto[0]).get()
    gateway = Mock()
    gateway.devolver_pix.side_effect = [
        TimeoutError("Falha transitória"),
        "referencia-teste",
    ]
    monkeypatch.setattr("pagamentos.servicos_devolucoes.obter_gateway", lambda: gateway)
    with pytest.raises(TimeoutError):
        executar_devolucao_pix(devolucao.id)
    devolucao.refresh_from_db()
    assert devolucao.estado == "pendente"
    assert devolucao.concluida_em is None
    executar_devolucao_pix(devolucao.id)
    assert (
        gateway.devolver_pix.call_args_list[0] == gateway.devolver_pix.call_args_list[1]
    )


def test_troca_apos_primeira_comanda_imprime_correcao_sem_reiniciar_preparo(contexto):
    from contas.models import Usuario
    from pedidos.servicos_impressao import (
        autorizar_envio_comanda,
        registrar_disparo_comanda,
        reservar_comanda,
    )

    unidade, pedido, _, _, _, cliente, _ = contexto
    estacao = uuid4()
    comanda, _ = reservar_comanda(unidade=unidade, estacao=estacao)
    argumentos = {
        "unidade": unidade,
        "estacao": estacao,
        "comanda_id": comanda.id,
        "reserva": comanda.reserva,
        "ator": Usuario.objects.get(pk=cliente.session["_auth_user_id"]),
    }
    autorizar_envio_comanda(**argumentos)
    registrar_disparo_comanda(**argumentos)
    assert ajustar(contexto).status_code == 200
    correcao, atualizado = reservar_comanda(unidade=unidade, estacao=estacao)
    assert correcao.revisao == 2
    assert atualizado.estado == "em_preparo"
    from pedidos.servicos import TransicaoPedidoInvalida, transicionar_pedido

    with pytest.raises(TransicaoPedidoInvalida):
        transicionar_pedido(
            pedido_id=pedido.id,
            unidade=unidade,
            ator=argumentos["ator"],
            para_estado="pronto",
        )
    assert atualizado.itens.get(pk=contexto[2][0].id).nome_snapshot == "Espresso"
    argumentos.update(comanda_id=correcao.id, reserva=correcao.reserva)
    autorizar_envio_comanda(**argumentos)
    registrar_disparo_comanda(**argumentos)
    pedido.refresh_from_db()
    assert pedido.estado == "em_preparo"
    assert pedido.eventos.filter(tipo="preparo_iniciado").count() == 1


def test_devolver_todos_os_itens_cancela_pedido_e_devolve_saldo_total(contexto):
    assert ajustar(contexto, tipo="devolucao", produto_id=None).status_code == 200
    unidade, pedido, itens, _, _, cliente, token = contexto
    entrada = {
        "tipo": "devolucao",
        "contato_confirmado": True,
        "motivo": "Cliente preferiu devolução",
        "chave": str(uuid4()),
    }
    resposta = _requisicao_json(
        cliente,
        "post",
        f"/api/administracao/unidades/bh/pedidos/{pedido.id}/itens/{itens[1].id}/ajustar/",
        entrada,
        token,
    )
    assert resposta.status_code == 200
    pedido.refresh_from_db()
    assert pedido.estado == "cancelado"
    from pagamentos.models import DevolucaoPix

    assert (
        sum(d.valor for d in DevolucaoPix.objetos.por_unidade(unidade)) == pedido.total
    )


def test_estorno_integral_apos_devolucao_parcial_pede_apenas_saldo(
    contexto, monkeypatch
):
    assert ajustar(contexto, tipo="devolucao", produto_id=None).status_code == 200
    from pagamentos.models import DevolucaoPix
    from pagamentos.servicos import solicitar_estorno
    from pagamentos.servicos_devolucoes import executar_devolucao_pix

    devolucao = DevolucaoPix.objetos.por_unidade(contexto[0]).get()
    gateway = Mock()
    gateway.devolver_pix.return_value = "referencia-teste"
    monkeypatch.setattr("pagamentos.servicos_devolucoes.obter_gateway", lambda: gateway)
    monkeypatch.setattr("pagamentos.servicos.obter_gateway", lambda: gateway)
    executar_devolucao_pix(devolucao.id)
    ator = _criar_operador(contexto[0], "admin_geral")
    solicitar_estorno(contexto[3].id, ator=ator)
    gateway.solicitar_estorno.assert_called_once_with(
        contexto[3].identificador_gateway, Decimal("8.50")
    )


def test_estorno_integral_aguarda_devolucao_parcial_pendente(contexto, monkeypatch):
    assert ajustar(contexto, tipo="devolucao", produto_id=None).status_code == 200
    from pagamentos.servicos import TransicaoPagamentoInvalida, solicitar_estorno

    gateway = Mock()
    monkeypatch.setattr("pagamentos.servicos.obter_gateway", lambda: gateway)
    ator = _criar_operador(contexto[0], "admin_geral")
    with pytest.raises(TransicaoPagamentoInvalida):
        solicitar_estorno(contexto[3].id, ator=ator)
    gateway.solicitar_estorno.assert_not_called()
    contexto[3].refresh_from_db()
    assert contexto[3].valor_devolvido == Decimal("0.00")
