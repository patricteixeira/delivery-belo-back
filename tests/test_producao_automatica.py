import json
from datetime import timedelta
from uuid import uuid4

import pytest
from django.conf import settings
from django.test import Client
from django.utils import timezone

from pagamentos.servicos import aprovar_pagamento
from pedidos.models import EstadoPedido
from pedidos.servicos import transicionar_pedido
from tests.test_api_pedidos_administrativos import _criar_operador
from tests.test_pagamentos import criar_pagamento, criar_pedido_simples, criar_unidade
from unidades.models import PapelUsuarioUnidade

pytestmark = pytest.mark.django_db


@pytest.fixture
def operacao():
    unidade = criar_unidade("bh")
    usuario = _criar_operador(unidade, papel=PapelUsuarioUnidade.ADMIN_GERAL)
    cliente = Client(enforce_csrf_checks=True)
    cliente.force_login(usuario)
    cliente.get("/api/autenticacao/csrf/")
    return unidade, usuario, cliente


def requisitar(cliente, metodo, caminho, dados):
    return getattr(cliente, metodo)(
        caminho,
        data=json.dumps(dados),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value,
    )


def configurar(cliente, **alteracoes):
    return requisitar(
        cliente,
        "patch",
        "/api/administracao/unidades/bh/configuracao-producao/",
        alteracoes,
    )


def pagar(unidade):
    pedido = criar_pedido_simples(unidade)
    pagamento = criar_pagamento(unidade, pedido)
    aprovar_pagamento(pagamento.id)
    pedido.refresh_from_db()
    return pedido, pagamento


def reservar(cliente, estacao):
    return requisitar(
        cliente,
        "post",
        "/api/administracao/unidades/bh/impressao/reservar/",
        {"estacao": str(estacao)},
    )


def enviar(cliente, reserva, estacao):
    return requisitar(
        cliente,
        "post",
        f"/api/administracao/unidades/bh/impressao/{reserva['id']}/enviar/",
        {"estacao": str(estacao), "reserva": reserva["reserva"]},
    )


def test_pagamento_aprovado_aceita_mas_aguarda_impressao_antes_do_preparo(operacao):
    unidade, _, _ = operacao
    pedido, pagamento = pagar(unidade)
    assert pedido.estado == EstadoPedido.CONFIRMADO
    assert pedido.aceito_em is not None
    assert list(pedido.eventos.values_list("tipo", flat=True)) == [
        "pagamento_confirmado",
        "aceite_automatico",
    ]
    assert pedido.eventos.get(tipo="aceite_automatico").ator is None
    aprovar_pagamento(pagamento.id)
    assert pedido.eventos.count() == 2


def registrar_disparo(cliente, reserva, estacao):
    return requisitar(
        cliente,
        "post",
        f"/api/administracao/unidades/bh/impressao/{reserva['id']}/registrar-disparo/",
        {"estacao": str(estacao), "reserva": reserva["reserva"]},
    )


def test_preparo_so_inicia_apos_disparo_da_impressao_e_registro_e_idempotente(operacao):
    unidade, _, cliente = operacao
    pedido, _ = pagar(unidade)
    estacao = uuid4()
    reserva = reservar(cliente, estacao).json()
    assert registrar_disparo(cliente, reserva, estacao).status_code == 409
    assert enviar(cliente, reserva, estacao).status_code == 200
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONFIRMADO
    assert registrar_disparo(cliente, reserva, uuid4()).status_code == 409
    assert registrar_disparo(cliente, reserva, estacao).status_code == 200
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.EM_PREPARO
    assert list(pedido.eventos.values_list("tipo", flat=True)) == [
        "pagamento_confirmado",
        "aceite_automatico",
        "impressao_solicitada",
        "impressao_disparada",
        "preparo_iniciado",
    ]
    assert registrar_disparo(cliente, reserva, estacao).status_code == 200
    assert pedido.eventos.count() == 5


def test_painel_nao_pula_impressao_pendente(operacao):
    unidade, _, cliente = operacao
    pedido, _ = pagar(unidade)
    resposta = requisitar(
        cliente,
        "patch",
        f"/api/administracao/unidades/bh/pedidos/{pedido.id}/estado/",
        {"estado": "em_preparo"},
    )
    assert resposta.status_code == 409
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONFIRMADO


def test_estacao_indisponivel_mantem_pedido_aceito_aguardando_impressao(operacao):
    unidade, _, _ = operacao
    pedido, _ = pagar(unidade)
    assert pedido.estado == EstadoPedido.CONFIRMADO
    assert pedido.aceito_em is not None


def test_padrao_automatico_persistido_e_aceite_manual_configuravel(operacao):
    unidade, usuario, cliente = operacao
    rota = "/api/administracao/unidades/bh/configuracao-producao/"
    assert cliente.get(rota).json() == {
        "aceite_automatico": True,
        "impressao_automatica": True,
    }
    assert configurar(cliente, aceite_automatico=False).status_code == 200
    unidade.refresh_from_db()
    assert unidade.aceite_automatico is False
    pedido, _ = pagar(unidade)
    assert pedido.estado == EstadoPedido.CONFIRMADO
    estacao = uuid4()
    assert reservar(cliente, estacao).status_code == 204
    aceite = requisitar(
        cliente,
        "post",
        f"/api/administracao/unidades/bh/pedidos/{pedido.id}/aceitar/",
        {},
    )
    assert aceite.status_code == 200
    assert aceite.json()["estado"] == EstadoPedido.CONFIRMADO
    assert aceite.json()["aceito_em"] is not None
    reserva = reservar(cliente, estacao).json()
    assert reserva["pedido"]["id"] == pedido.id
    assert enviar(cliente, reserva, estacao).status_code == 200
    assert registrar_disparo(cliente, reserva, estacao).status_code == 200
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.EM_PREPARO
    assert pedido.eventos.get(tipo="aceite_manual").ator == usuario


def test_registro_tardio_nao_regride_pedido_pronto(operacao):
    unidade, usuario, cliente = operacao
    pedido, _ = pagar(unidade)
    estacao = uuid4()
    reserva = reservar(cliente, estacao).json()
    enviar(cliente, reserva, estacao)
    registrar_disparo(cliente, reserva, estacao)
    transicionar_pedido(
        pedido_id=pedido.id,
        unidade=unidade,
        para_estado=EstadoPedido.PRONTO,
        ator=usuario,
    )
    assert registrar_disparo(cliente, reserva, estacao).status_code == 200
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.PRONTO


def test_disparo_de_pedido_cancelado_nao_inicia_preparo(operacao):
    unidade, _, cliente = operacao
    pedido, _ = pagar(unidade)
    estacao = uuid4()
    reserva = reservar(cliente, estacao).json()
    enviar(cliente, reserva, estacao)
    pedido.estado = EstadoPedido.CANCELADO
    pedido.save(update_fields=["estado"])
    assert registrar_disparo(cliente, reserva, estacao).status_code == 409
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CANCELADO


def test_aceite_sem_pagamento_e_bloqueado_e_repeticao_nao_duplica(operacao):
    unidade, _, cliente = operacao
    configurar(cliente, aceite_automatico=False)
    pedido = criar_pedido_simples(unidade)
    rota = f"/api/administracao/unidades/bh/pedidos/{pedido.id}/aceitar/"
    assert requisitar(cliente, "post", rota, {}).status_code == 409
    pagamento = criar_pagamento(unidade, pedido)
    aprovar_pagamento(pagamento.id)
    assert requisitar(cliente, "post", rota, {}).status_code == 200
    assert requisitar(cliente, "post", rota, {}).status_code == 200
    assert pedido.eventos.filter(tipo="aceite_manual").count() == 1


@pytest.mark.django_db(transaction=True)
def test_duas_estacoes_simultaneas_nao_recebem_duas_vias(operacao):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    unidade, _, cliente = operacao
    pagar(unidade)
    barreira = Barrier(2)

    def disputar():
        close_old_connections()
        concorrente = Client(enforce_csrf_checks=True)
        concorrente.cookies = cliente.cookies.copy()
        try:
            barreira.wait(timeout=10)
            return reservar(concorrente, uuid4()).status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        respostas = list(executor.map(lambda _: disputar(), range(2)))
    assert sorted(respostas) == [200, 409]


def test_comanda_nao_inicia_preparo_de_pedido_ja_pronto(operacao):
    unidade, ator, cliente = operacao
    pedido, _ = pagar(unidade)
    estacao = uuid4()
    reserva = reservar(cliente, estacao).json()
    enviar(cliente, reserva, estacao)
    registrar_disparo(cliente, reserva, estacao)
    transicionar_pedido(
        pedido_id=pedido.id, unidade=unidade, para_estado=EstadoPedido.PRONTO, ator=ator
    )
    assert enviar(cliente, reserva, estacao).status_code == 409
    assert reservar(cliente, estacao).status_code == 204


def test_configuracao_reconsultada_na_confirmacao_e_nao_no_checkout(operacao):
    unidade, _, cliente = operacao
    pedido = criar_pedido_simples(unidade)
    pagamento = criar_pagamento(unidade, pedido)
    assert configurar(cliente, aceite_automatico=False).status_code == 200
    aprovar_pagamento(pagamento.id)
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONFIRMADO


def test_pedido_sem_pagamento_nao_tem_comanda(operacao):
    unidade, _, cliente = operacao
    criar_pedido_simples(unidade)
    assert reservar(cliente, uuid4()).status_code == 204


def test_comanda_reservada_nao_e_entregue_a_outra_estacao(operacao):
    unidade, _, cliente = operacao
    pedido, _ = pagar(unidade)
    estacao = uuid4()
    resposta = reservar(cliente, estacao)
    assert resposta.status_code == 200
    reserva = resposta.json()
    assert reserva["pedido"]["id"] == pedido.id
    assert reserva["pedido"]["estado"] == EstadoPedido.CONFIRMADO
    assert reservar(cliente, uuid4()).status_code == 409
    assert reservar(cliente, estacao).json()["reserva"] == reserva["reserva"]
    assert enviar(cliente, reserva, uuid4()).status_code == 409
    assert enviar(cliente, reserva, estacao).status_code == 200
    assert enviar(cliente, reserva, estacao).status_code == 409
    assert reservar(cliente, estacao).status_code == 204


def test_repeticao_do_webhook_nao_enfileira_outra_via(operacao):
    unidade, _, cliente = operacao
    _, pagamento = pagar(unidade)
    estacao = uuid4()
    reserva = reservar(cliente, estacao).json()
    assert enviar(cliente, reserva, estacao).status_code == 200
    aprovar_pagamento(pagamento.id)
    assert reservar(cliente, estacao).status_code == 204


def test_reserva_abandonada_e_recuperavel_sem_reenviar_comanda_enviada(operacao):
    unidade, _, cliente = operacao
    pagar(unidade)
    instante = timezone.now()
    from unittest.mock import patch

    with patch("pedidos.servicos_impressao.timezone.now", return_value=instante):
        primeira = reservar(cliente, uuid4())
    assert primeira.status_code == 200
    estacao = uuid4()
    with patch(
        "pedidos.servicos_impressao.timezone.now",
        return_value=instante + timedelta(minutes=3),
    ):
        recuperada = reservar(cliente, estacao)
        assert recuperada.status_code == 200
        assert recuperada.json()["reserva"] != primeira.json()["reserva"]
        assert enviar(cliente, recuperada.json(), estacao).status_code == 200
    with patch(
        "pedidos.servicos_impressao.timezone.now",
        return_value=instante + timedelta(minutes=6),
    ):
        assert reservar(cliente, uuid4()).status_code == 204


def test_desligar_impressao_nao_bloqueia_o_preparo(operacao):
    unidade, _, cliente = operacao
    assert configurar(cliente, impressao_automatica=False).status_code == 200
    pedido, _ = pagar(unidade)
    assert pedido.estado == EstadoPedido.EM_PREPARO
    assert reservar(cliente, uuid4()).status_code == 204


def test_atendente_pode_alterar_impressao_mas_nao_aceite_e_avancar_pedido_pago(
    operacao,
):
    unidade, _, _ = operacao
    cliente = Client(enforce_csrf_checks=True)
    cliente.force_login(_criar_operador(unidade))
    cliente.get("/api/autenticacao/csrf/")
    rota = "/api/administracao/unidades/bh/configuracao-producao/"
    assert cliente.get(rota).status_code == 200
    pedido, _ = pagar(unidade)
    rota_estado = f"/api/administracao/unidades/bh/pedidos/{pedido.id}/estado/"
    assert (
        requisitar(cliente, "patch", rota_estado, {"estado": "em_preparo"}).status_code
        == 409
    )
    assert (
        configurar(
            cliente, aceite_automatico=False, impressao_automatica=False
        ).status_code
        == 403
    )
    assert cliente.get(rota).json()["impressao_automatica"] is True
    resposta = configurar(cliente, impressao_automatica=False)
    assert resposta.status_code == 200
    assert resposta.json() == {"aceite_automatico": True, "impressao_automatica": False}
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONFIRMADO
    assert reservar(cliente, uuid4()).status_code == 204
    assert (
        requisitar(cliente, "patch", rota_estado, {"estado": "em_preparo"}).status_code
        == 200
    )
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.EM_PREPARO
    assert pedido.comanda_automatica.disparada_em is None
    assert configurar(cliente, impressao_automatica=True).status_code == 200
    assert reservar(cliente, uuid4()).status_code == 204


def test_atendente_sem_vinculo_nao_pode_alterar_impressao_de_outra_unidade(operacao):
    _, _, cliente = operacao
    outra_unidade = criar_unidade("outra")
    cliente.force_login(_criar_operador(outra_unidade))
    cliente.get("/api/autenticacao/csrf/")
    assert configurar(cliente, impressao_automatica=False).status_code == 403


def test_impressao_desligada_libera_avanco_com_correcao_pendente(operacao):
    from pedidos.servicos_impressao import enfileirar_correcao_comanda

    unidade, _, cliente = operacao
    pedido, _ = pagar(unidade)
    estacao = uuid4()
    reserva = reservar(cliente, estacao).json()
    assert enviar(cliente, reserva, estacao).status_code == 200
    assert registrar_disparo(cliente, reserva, estacao).status_code == 200
    pedido.refresh_from_db()
    enfileirar_correcao_comanda(pedido)
    rota_estado = f"/api/administracao/unidades/bh/pedidos/{pedido.id}/estado/"
    assert (
        requisitar(cliente, "patch", rota_estado, {"estado": "pronto"}).status_code
        == 409
    )
    assert configurar(cliente, impressao_automatica=False).status_code == 200
    assert (
        requisitar(cliente, "patch", rota_estado, {"estado": "pronto"}).status_code
        == 200
    )
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.PRONTO
    assert pedido.comanda_automatica.disparada_em is None


def test_configuracao_producao_tem_auditoria(operacao):
    unidade, usuario, cliente = operacao
    assert configurar(cliente, aceite_automatico=False).status_code == 200
    from auditoria.models import EventoAuditoria

    evento = EventoAuditoria.objetos.por_unidade(unidade).get(
        recurso="configuracao-producao"
    )
    assert evento.usuario == usuario
    assert evento.antes["aceite_automatico"] is True
    assert evento.depois["aceite_automatico"] is False


def test_impressao_exige_csrf_sessao_e_unidade_correta(operacao):
    unidade, _, cliente = operacao
    pagar(unidade)
    rota = "/api/administracao/unidades/bh/impressao/reservar/"
    assert Client().post(rota).status_code == 401
    assert (
        cliente.post(
            rota, data={"estacao": str(uuid4())}, content_type="application/json"
        ).status_code
        == 403
    )
    assert (
        requisitar(
            cliente, "post", rota.replace("/bh/", "/sp/"), {"estacao": str(uuid4())}
        ).status_code
        == 404
    )


def test_valores_invalidos_nao_mudam_o_padrao(operacao):
    _, _, cliente = operacao
    assert configurar(cliente, aceite_automatico="invalido").status_code == 400
    assert reservar(cliente, "invalido").status_code == 400


def test_gestao_recupera_envio_interrompido_sem_liberar_preparo_antecipado(operacao):
    from unittest.mock import patch

    unidade, _, cliente = operacao
    pedido, _ = pagar(unidade)
    estacao = uuid4()
    reserva = reservar(cliente, estacao).json()
    enviar(cliente, reserva, estacao)
    rota = f"/api/administracao/unidades/bh/pedidos/{pedido.id}/reenviar-comanda/"
    assert requisitar(cliente, "post", rota, {}).status_code == 409
    with patch(
        "pedidos.servicos_impressao.timezone.now",
        return_value=timezone.now() + timedelta(minutes=3),
    ):
        assert requisitar(cliente, "post", rota, {}).status_code == 200
        assert registrar_disparo(cliente, reserva, estacao).status_code == 409
        nova = reservar(cliente, estacao).json()
        assert nova["reserva"] != reserva["reserva"]
        pedido.refresh_from_db()
        assert pedido.estado == EstadoPedido.CONFIRMADO
        assert enviar(cliente, nova, estacao).status_code == 200
        assert registrar_disparo(cliente, nova, estacao).status_code == 200
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.EM_PREPARO


def test_atendente_nao_rearma_impressao(operacao):
    unidade, _, _ = operacao
    pedido, _ = pagar(unidade)
    cliente = Client()
    cliente.force_login(_criar_operador(unidade))
    assert (
        cliente.post(
            f"/api/administracao/unidades/bh/pedidos/{pedido.id}/reenviar-comanda/",
            {},
            content_type="application/json",
        ).status_code
        == 403
    )


def alertas(cliente):
    return (
        cliente.get("/api/administracao/unidades/bh/pedidos/").json().get("alertas", [])
    )


def test_avisa_sem_impressao_apos_um_minuto_e_remove_apos_disparo(operacao):
    unidade, _, cliente = operacao
    pedido, _ = pagar(unidade)
    assert not alertas(cliente)
    comanda = pedido.comanda_automatica
    comanda.criado_em = timezone.now() - timedelta(seconds=61)
    comanda.save(update_fields=["criado_em"])
    avisos = alertas(cliente)
    assert [a["codigo"] for a in avisos] == ["impressao"]
    assert pedido.numero in avisos[0]["mensagem"]
    assert pedido.cliente_telefone not in str(avisos)
    estacao = uuid4()
    reserva = reservar(cliente, estacao).json()
    assert enviar(cliente, reserva, estacao).status_code == 200
    assert registrar_disparo(cliente, reserva, estacao).status_code == 200
    assert not alertas(cliente)


def test_alerta_de_corrida_incerta_sem_nova_solicitacao(operacao):
    from pedidos.models import EntregaIfood

    unidade, _, cliente = operacao
    pedido, _ = pagar(unidade)
    entrega = EntregaIfood.objects.create(pedido=pedido, estado="incerto")
    assert [a["codigo"] for a in alertas(cliente)] == ["entrega"]
    entrega.refresh_from_db()
    assert entrega.estado == "incerto"


def test_alerta_de_pagamento_em_consulta_atrasada_sem_aprovar(operacao):
    unidade, _, cliente = operacao
    pagamento = criar_pagamento(unidade, criar_pedido_simples(unidade))
    pagamento.expira_em = timezone.now() - timedelta(minutes=2)
    pagamento.save(update_fields=["expira_em"])
    assert [a["codigo"] for a in alertas(cliente)] == ["pagamento"]
    pagamento.refresh_from_db()
    assert pagamento.estado == "pendente"


def test_fila_sem_consulta_extra_por_comanda(operacao, django_assert_max_num_queries):
    from pedidos.serializadores import PedidoAdministrativoSerializer
    from pedidos.servicos import consultar_fila_pedidos

    unidade, _, _ = operacao
    from pedidos.models import ItemPedido

    for numero in range(2, 6):
        pedido = criar_pedido_simples(unidade)
        pedido.numero = f"BH-{numero:03}"
        pedido.save(update_fields=["numero"])
        for _ in range(3):
            ItemPedido.objects.create(
                pedido=pedido,
                nome_snapshot="Café",
                preco_unitario_snapshot=5,
                quantidade=1,
            )
        aprovar_pagamento(criar_pagamento(unidade, pedido).id)
    with django_assert_max_num_queries(6):
        assert (
            len(
                PedidoAdministrativoSerializer(
                    consultar_fila_pedidos(unidade=unidade), many=True
                ).data
            )
            == 4
        )


def test_lote_de_40_pagamentos_com_reentrega_preserva_comandas_e_valores(operacao):
    from pedidos.models import ComandaImpressao, Pedido

    unidade, _, cliente = operacao
    for numero in range(2, 42):
        pedido = criar_pedido_simples(unidade)
        pedido.numero = f"BH-{numero:03}"
        pedido.save(update_fields=["numero"])
        pagamento = criar_pagamento(unidade, pedido)
        aprovar_pagamento(pagamento.id)
        aprovar_pagamento(pagamento.id)
    assert ComandaImpressao.objetos.por_unidade(unidade).count() == 40
    assert Pedido.objetos.por_unidade(unidade).filter(estado="confirmado").count() == 40
    fila = cliente.get("/api/administracao/unidades/bh/pedidos/").json()["pedidos"]
    assert len(fila) == 40
    assert len({item["numero"] for item in fila}) == 40
    assert all(item["valores"]["total"] == "50.00" for item in fila)


def test_aviso_de_pix_so_para_a_loja_afetada_e_some_na_recuperacao(
    operacao, monkeypatch
):
    from pagamentos import tarefas
    from pagamentos.gateway import GatewayPixIndisponivel

    unidade, _, cliente = operacao
    outra = criar_unidade("sp")
    externo = criar_pagamento(outra, criar_pedido_simples(outra))
    local = criar_pagamento(unidade, criar_pedido_simples(unidade))

    def falhou(*args):
        raise GatewayPixIndisponivel()

    monkeypatch.setattr(tarefas, "conciliar_evento_pagamento", falhou)
    tarefas.conciliar_pix_periodico(externo.identificador_gateway)
    assert not alertas(cliente)
    tarefas.conciliar_pix_periodico(local.identificador_gateway)
    assert [aviso["codigo"] for aviso in alertas(cliente)] == ["pagamento"]
    monkeypatch.setattr(tarefas, "conciliar_evento_pagamento", lambda *args: None)
    tarefas.conciliar_pix_periodico(local.identificador_gateway)
    tarefas.conciliar_pix_periodico(externo.identificador_gateway)
    assert not alertas(cliente)
