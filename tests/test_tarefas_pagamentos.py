from datetime import timedelta
from decimal import Decimal
from unittest.mock import Mock

import pytest
from django.utils import timezone

from config.celery import app as app_celery
from execucao.models import TarefaMorta
from pagamentos.gateway import GatewayPixFalso, GatewayPixIndisponivel
from pagamentos.models import EstadoPagamento
from pagamentos.servicos import criar_cobranca_pix, expirar_pagamento
from pagamentos.tarefas import (
    executar_estorno,
    expirar_pagamentos_pendentes,
    processar_evento_pagamento,
    verificar_pagamentos_pendentes,
)
from pedidos.models import EstadoPedido, EventoPedido
from tests.test_estorno import criar_ator
from tests.test_pagamentos import criar_pedido_simples, criar_unidade


@pytest.fixture
def pagamento():
    return criar_cobranca_pix(criar_pedido_simples(criar_unidade("tarefas")))


def envelhecer(pagamento):
    pagamento.criado_em = timezone.now() - timedelta(minutes=3)
    pagamento.expira_em = timezone.now() - timedelta(seconds=1)
    pagamento.save(update_fields=["criado_em", "expira_em"])


@pytest.mark.django_db
def test_evento_reconsulta_gateway_e_confirma_uma_vez(pagamento):
    GatewayPixFalso().aprovar(pagamento.identificador_gateway)

    for _ in range(2):
        processar_evento_pagamento.apply(args=(pagamento.identificador_gateway,)).get()

    pagamento.refresh_from_db()
    pagamento.pedido.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.APROVADO
    assert pagamento.pedido.estado == EstadoPedido.CONFIRMADO
    assert EventoPedido.objects.filter(tipo="pagamento_confirmado").count() == 1


@pytest.mark.django_db
def test_evento_sem_pagamento_conhecido_nao_produz_efeito():
    processar_evento_pagamento.apply(args=("desconhecido",)).get()
    assert not EventoPedido.objects.exists()


@pytest.mark.django_db
def test_gateway_pendente_nao_confirma_por_chegada_de_evento(pagamento):
    processar_evento_pagamento.apply(args=(pagamento.identificador_gateway,)).get()
    pagamento.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.PENDENTE


@pytest.mark.django_db
def test_rede_de_seguranca_recupera_pagamento_sem_webhook(pagamento):
    envelhecer(pagamento)
    GatewayPixFalso().aprovar(pagamento.identificador_gateway)

    verificar_pagamentos_pendentes.apply().get()

    pagamento.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.APROVADO


@pytest.mark.django_db
def test_varredura_rapida_confirma_pix_com_cinco_segundos_uma_vez(
    pagamento, monkeypatch
):
    agora = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: agora)
    verificacao = app_celery.tasks.get("pagamentos.tarefas.verificar_pix_pendentes")
    assert verificacao is not None
    pagamento.criado_em = agora - timedelta(seconds=4)
    pagamento.save(update_fields=["criado_em"])
    GatewayPixFalso().aprovar(pagamento.identificador_gateway)
    verificacao.apply().get()
    pagamento.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.PENDENTE

    pagamento.criado_em = agora - timedelta(seconds=5)
    pagamento.save(update_fields=["criado_em"])
    verificacao.apply().get()
    pagamento.refresh_from_db()
    pagamento.pedido.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.APROVADO
    assert pagamento.pedido.estado == EstadoPedido.CONFIRMADO
    processar_evento_pagamento.apply(args=(pagamento.identificador_gateway,)).get()
    assert (
        EventoPedido.objects.filter(
            pedido=pagamento.pedido, tipo="pagamento_confirmado"
        ).count()
        == 1
    )
    assert pagamento.pedido.comanda_automatica.revisao == 1


@pytest.mark.django_db
def test_varredura_rapida_consulta_novamente_no_ciclo_seguinte(pagamento, monkeypatch):
    pagamento.criado_em = timezone.now() - timedelta(seconds=15)
    pagamento.save(update_fields=["criado_em"])
    gateway = Mock()
    gateway.consultar.side_effect = GatewayPixIndisponivel("limite temporário")
    verificacao = app_celery.tasks["pagamentos.tarefas.verificar_pix_pendentes"]
    with monkeypatch.context() as alterar:
        alterar.setattr("pagamentos.servicos.obter_gateway", lambda: gateway)
        verificacao.apply().get()
        gateway.consultar.assert_called_once_with(pagamento.identificador_gateway)
    pagamento.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.PENDENTE

    GatewayPixFalso().aprovar(pagamento.identificador_gateway)
    verificacao.apply().get()
    pagamento.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.APROVADO


@pytest.mark.django_db
def test_expiracao_cancela_pedido_sem_cobranca_viva(pagamento):
    envelhecer(pagamento)

    expirar_pagamentos_pendentes.apply().get()
    expirar_pagamentos_pendentes.apply().get()

    pagamento.refresh_from_db()
    pagamento.pedido.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.EXPIRADO
    assert pagamento.pedido.estado == EstadoPedido.CANCELADO
    evento = EventoPedido.objects.get(tipo="pagamento_expirado")
    assert evento.ator is None


@pytest.mark.django_db
def test_expiracao_consulta_gateway_antes_de_cancelar_pago(pagamento):
    envelhecer(pagamento)
    GatewayPixFalso().aprovar(pagamento.identificador_gateway)

    expirar_pagamentos_pendentes.apply().get()

    pagamento.pedido.refresh_from_db()
    assert pagamento.pedido.estado == EstadoPedido.CONFIRMADO
    assert not EventoPedido.objects.filter(tipo="pagamento_expirado").exists()


@pytest.mark.django_db
def test_expiracao_nao_cancela_pedido_com_pix_regenerado(pagamento):
    expirar_pagamento(pagamento.id)
    nova = criar_cobranca_pix(pagamento.pedido)

    expirar_pagamentos_pendentes.apply().get()

    nova.refresh_from_db()
    nova.pedido.refresh_from_db()
    assert nova.estado == EstadoPagamento.PENDENTE
    assert nova.pedido.estado == EstadoPedido.CRIADO


@pytest.mark.django_db
def test_pagamento_recente_nao_entra_na_varredura(pagamento, monkeypatch):
    gateway = Mock()
    monkeypatch.setattr("pagamentos.servicos.obter_gateway", lambda: gateway)

    verificar_pagamentos_pendentes.apply().get()
    expirar_pagamentos_pendentes.apply().get()

    gateway.consultar.assert_not_called()


@pytest.mark.django_db
def test_divergencia_monetaria_nao_confirma_e_fica_auditada(pagamento):
    pagamento.valor = Decimal("49.00")
    pagamento.save(update_fields=["valor"])
    GatewayPixFalso().aprovar(pagamento.identificador_gateway)

    for _ in range(2):
        processar_evento_pagamento.apply(args=(pagamento.identificador_gateway,)).get()

    pagamento.refresh_from_db()
    pagamento.pedido.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.PENDENTE
    assert pagamento.pedido.estado == EstadoPedido.CRIADO
    assert EventoPedido.objects.filter(tipo="pagamento_divergente").count() == 1


@pytest.mark.django_db
def test_tarefa_sem_retries_registra_falha_e_nao_perde_pagamento(
    pagamento, monkeypatch
):
    gateway = Mock()
    gateway.consultar.side_effect = TimeoutError("Consulta indisponível")
    monkeypatch.setattr("pagamentos.servicos.obter_gateway", lambda: gateway)
    monkeypatch.setattr(processar_evento_pagamento, "max_retries", 0)

    resultado = processar_evento_pagamento.apply(
        args=(pagamento.identificador_gateway,), throw=False
    )

    assert resultado.failed()
    morta = TarefaMorta.objects.get()
    assert morta.tentativas == 1
    assert morta.payload["args"] == [pagamento.identificador_gateway]
    pagamento.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.PENDENTE


@pytest.mark.django_db
def test_estorno_pode_ser_executado_pelo_worker(pagamento):
    GatewayPixFalso().aprovar(pagamento.identificador_gateway)
    processar_evento_pagamento.apply(args=(pagamento.identificador_gateway,)).get()
    ator = criar_ator(pagamento.unidade)

    executar_estorno.apply(args=(pagamento.id, ator.id)).get()

    pagamento.refresh_from_db()
    assert pagamento.estado == EstadoPagamento.ESTORNADO
