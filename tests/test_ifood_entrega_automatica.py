from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest
from django.utils import timezone

from pagamentos.servicos import aprovar_pagamento
from pedidos.models import ItemPedido, TipoEntrega
from tests.test_pagamentos import criar_pagamento, criar_pedido_simples, criar_unidade

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def configurar_ifood(settings):
    settings.IFOOD_ENTREGA_AUTOMATICA_UNIDADE = "bh"
    settings.IFOOD_LOJA_ID = "7c1bba07-4785-4eb5-9df2-f60abcccfc6b"
    settings.IFOOD_APLICATIVO_ID = "app-teste"
    settings.IFOOD_APLICATIVO_SEGREDO = "segredo-teste"
    settings.AMAZON_LOCATION_CHAVE = "chave-teste"


@pytest.fixture
def pedido_entrega():
    unidade = criar_unidade("bh")
    unidade.impressao_automatica = False
    unidade.save(update_fields=["impressao_automatica"])
    pedido = criar_pedido_simples(unidade)
    pedido.tipo_entrega = TipoEntrega.ENTREGA
    pedido.endereco = {
        "logradouro": "Rua de Teste",
        "numero": "100",
        "bairro": "Savassi",
        "cidade": "Belo Horizonte",
        "cep": "30130-174",
    }
    pedido.save(update_fields=["tipo_entrega", "endereco"])
    ItemPedido.objects.create(
        pedido=pedido,
        nome_snapshot="Café",
        quantidade=1,
        preco_unitario_snapshot=pedido.subtotal,
    )
    return unidade, pedido


@pytest.fixture
def api_falsa(monkeypatch):
    from pedidos import servicos_ifood

    chamadas = []
    cotacao_id = UUID("0a5bfcb5-a565-4c54-88eb-37123ec00335")
    entrega_id = UUID("951c3667-8361-4ff7-bc9b-1349328b4030")

    def solicitar(corpo):
        chamadas.append(corpo)
        return SimpleNamespace(
            identificador=entrega_id,
            link_rastreio=f"https://meupedido.ifood.com.br/{entrega_id}",
        )

    cliente = SimpleNamespace(
        cotar=lambda **_: SimpleNamespace(
            identificador=cotacao_id,
            valor=Decimal("11.99"),
            expira_em=timezone.now() + timedelta(minutes=5),
        ),
        solicitar_entrega=solicitar,
    )
    monkeypatch.setattr(servicos_ifood, "_cliente_ifood", lambda: cliente)
    monkeypatch.setattr(
        servicos_ifood, "coordenadas_de_entrega", lambda _: (-19.94, -43.93, "MG")
    )
    return cliente, chamadas


def test_sem_chave_da_aws_nao_agenda_corrida(settings, pedido_entrega, api_falsa):
    from pedidos.models import EntregaIfood

    settings.AMAZON_LOCATION_CHAVE = ""
    unidade, pedido = pedido_entrega
    aprovar_pagamento(criar_pagamento(unidade, pedido).id)
    assert not EntregaIfood.objects.filter(pedido=pedido).exists()


def test_pagamento_e_aceite_automatico_despacham_uma_unica_vez(
    pedido_entrega, api_falsa
):
    from pedidos.models import EntregaIfood, EstadoEntregaIfood
    from pedidos.servicos_ifood import processar_entregas_ifood

    unidade, pedido = pedido_entrega
    _, chamadas = api_falsa
    pagamento = criar_pagamento(unidade, pedido)
    processar_entregas_ifood()
    assert chamadas == []

    aprovar_pagamento(pagamento.id)
    processar_entregas_ifood()
    processar_entregas_ifood()

    assert len(chamadas) == 1
    corpo = chamadas[0]
    assert corpo["delivery"]["deliveryAddress"]["postalCode"] == "30130174"
    assert corpo["delivery"]["deliveryAddress"]["state"] == "MG"
    assert (
        corpo["delivery"]["preparationTime"] == unidade.tempo_estimado_retirada_min * 60
    )
    assert "payments" not in corpo
    entrega = EntregaIfood.objects.get(pedido=pedido)
    assert entrega.estado == EstadoEntregaIfood.SOLICITADA
    assert entrega.valor_cotado == Decimal("11.99")
    assert entrega.link_rastreio.startswith("https://meupedido.ifood.com.br/")

    from django.test import Client

    resposta = Client().get(f"/api/pedidos/{pedido.codigo_publico}/")
    assert resposta.status_code == 200
    assert resposta.json()["link_rastreio_ifood"] == entrega.link_rastreio


def test_resposta_inconclusiva_nao_gera_segunda_corrida(pedido_entrega, api_falsa):
    from pedidos.ifood_sob_demanda import SolicitacaoIfoodSemConfirmacao
    from pedidos.models import EntregaIfood, EstadoEntregaIfood
    from pedidos.servicos_ifood import processar_entregas_ifood

    unidade, pedido = pedido_entrega
    cliente, chamadas = api_falsa

    def falhar(corpo):
        chamadas.append(corpo)
        raise SolicitacaoIfoodSemConfirmacao("A solicitação pode ter chegado ao iFood.")

    cliente.solicitar_entrega = falhar
    aprovar_pagamento(criar_pagamento(unidade, pedido).id)
    processar_entregas_ifood()
    processar_entregas_ifood()
    assert len(chamadas) == 1
    assert EntregaIfood.objects.get(pedido=pedido).estado == EstadoEntregaIfood.INCERTO


def test_pedido_sem_pagamento_nao_compartilha_endereco(
    pedido_entrega, api_falsa, monkeypatch
):
    from unittest.mock import Mock

    from pedidos import servicos_ifood
    from pedidos.models import EntregaIfood

    _, pedido = pedido_entrega
    EntregaIfood.objects.create(pedido=pedido)
    localizar = Mock(return_value=(-19.94, -43.93, "MG"))
    monkeypatch.setattr(servicos_ifood, "coordenadas_de_entrega", localizar)
    servicos_ifood.processar_entregas_ifood()
    localizar.assert_not_called()
    assert not api_falsa[1]


def test_cancelamento_enquanto_aguarda_na_fila_nao_compartilha_endereco(
    pedido_entrega, api_falsa, monkeypatch
):
    from unittest.mock import Mock

    from pedidos import servicos_ifood
    from pedidos.models import EstadoPedido

    unidade, pedido = pedido_entrega
    aprovar_pagamento(criar_pagamento(unidade, pedido).id)
    localizar = Mock(return_value=(-19.94, -43.93, "MG"))

    def conectar():
        pedido.estado = EstadoPedido.CANCELADO
        pedido.save(update_fields=["estado"])
        return api_falsa[0]

    monkeypatch.setattr(servicos_ifood, "_cliente_ifood", conectar)
    monkeypatch.setattr(servicos_ifood, "coordenadas_de_entrega", localizar)
    servicos_ifood.processar_entregas_ifood()
    localizar.assert_not_called()


def test_mudanca_durante_cotacao_nao_envia_dados_antigos(pedido_entrega, api_falsa):
    from pedidos.servicos_ifood import processar_entregas_ifood

    unidade, pedido = pedido_entrega
    cliente, chamadas = api_falsa
    cotar = cliente.cotar

    def atualizar_destino(**dados):
        pedido.endereco["numero"] = "999"
        pedido.save(update_fields=["endereco"])
        return cotar(**dados)

    cliente.cotar = atualizar_destino
    aprovar_pagamento(criar_pagamento(unidade, pedido).id)
    processar_entregas_ifood()
    assert not chamadas


@pytest.mark.parametrize("fase", ["localizacao", "entrega"])
def test_erro_externo_nao_persiste_dados_privados(
    pedido_entrega, api_falsa, monkeypatch, fase
):
    from pedidos import servicos_ifood
    from pedidos.ifood_sob_demanda import EntregaIfoodIndisponivel
    from pedidos.models import EntregaIfood

    unidade, pedido = pedido_entrega
    cliente, _ = api_falsa

    def falhar(_dados):
        erro = ValueError if fase == "localizacao" else EntregaIfoodIndisponivel
        raise erro("contato-privado@exemplo.invalid")

    if fase == "localizacao":
        monkeypatch.setattr(servicos_ifood, "coordenadas_de_entrega", falhar)
    else:
        cliente.solicitar_entrega = falhar
    aprovar_pagamento(criar_pagamento(unidade, pedido).id)
    servicos_ifood.processar_entregas_ifood()
    entrega = EntregaIfood.objects.get(pedido=pedido)
    assert entrega.ocorrencia
    assert "contato-privado" not in entrega.ocorrencia


def test_retirada_nao_solicita_entregador(pedido_entrega, api_falsa):
    from pedidos.models import EntregaIfood
    from pedidos.servicos_ifood import processar_entregas_ifood

    unidade, pedido = pedido_entrega
    _, chamadas = api_falsa
    pedido.tipo_entrega = TipoEntrega.RETIRADA
    pedido.save(update_fields=["tipo_entrega"])
    aprovar_pagamento(criar_pagamento(unidade, pedido).id)
    processar_entregas_ifood()
    assert chamadas == []
    assert not EntregaIfood.objects.filter(pedido=pedido).exists()


def test_disparo_da_impressao_libera_entrega_sem_acao_extra(pedido_entrega, api_falsa):
    from uuid import uuid4

    from django.test import Client

    from pedidos.servicos_ifood import processar_entregas_ifood
    from tests.test_api_pedidos_administrativos import _criar_operador
    from tests.test_producao_automatica import enviar, registrar_disparo, reservar

    unidade, pedido = pedido_entrega
    _, chamadas = api_falsa
    unidade.impressao_automatica = True
    unidade.save(update_fields=["impressao_automatica"])

    aprovar_pagamento(criar_pagamento(unidade, pedido).id)
    processar_entregas_ifood()
    assert chamadas == []

    cliente = Client(enforce_csrf_checks=True)
    cliente.force_login(_criar_operador(unidade))
    cliente.get("/api/autenticacao/csrf/")
    estacao = uuid4()
    resposta = reservar(cliente, estacao)
    assert resposta.status_code == 200
    reserva = resposta.json()
    assert enviar(cliente, reserva, estacao).status_code == 200
    processar_entregas_ifood()
    assert chamadas == []

    assert registrar_disparo(cliente, reserva, estacao).status_code == 200
    assert registrar_disparo(cliente, reserva, estacao).status_code == 200
    processar_entregas_ifood()
    assert len(chamadas) == 1


def test_retorno_do_ifood_atualiza_pedido_sem_acao_da_equipe(pedido_entrega, api_falsa):
    from pedidos.models import EntregaIfood, EstadoEntregaIfood, EstadoPedido
    from pedidos.servicos_ifood import (
        processar_entregas_ifood,
        sincronizar_entregas_ifood,
    )

    unidade, pedido = pedido_entrega
    cliente, _ = api_falsa
    aprovar_pagamento(criar_pagamento(unidade, pedido).id)
    processar_entregas_ifood()
    entrega = EntregaIfood.objects.get(pedido=pedido)
    confirmou = []
    momento = timezone.now()
    base = {
        "merchantId": "7c1bba07-4785-4eb5-9df2-f60abcccfc6b",
        "orderId": str(entrega.identificador),
    }
    saiu = {
        **base,
        "id": "0a5bfcb5-a565-4c54-88eb-37123ec00335",
        "fullCode": "DELIVERY_IN_TRANSIT",
        "createdAt": momento.isoformat(),
    }
    concluiu = {
        **base,
        "id": "951c3667-8361-4ff7-bc9b-1349328b4030",
        "fullCode": "DELIVERY_CONCLUDED",
        "createdAt": (momento + timedelta(seconds=1)).isoformat(),
    }
    cliente.consultar_eventos = lambda: [concluiu, saiu]
    cliente.confirmar_eventos = confirmou.extend
    sincronizar_entregas_ifood()
    sincronizar_entregas_ifood()

    pedido.refresh_from_db()
    entrega.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONCLUIDO
    assert entrega.estado == EstadoEntregaIfood.CONCLUIDA
    assert pedido.eventos.filter(tipo="entrega_ifood_em_transito").count() == 1
    assert pedido.eventos.filter(tipo="entrega_ifood_concluida").count() == 1
    assert set(confirmou) == {saiu["id"], concluiu["id"]}
