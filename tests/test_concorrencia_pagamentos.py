from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import sleep

import pytest
from django.db import connections

from pagamentos.gateway import GatewayPixFalso
from pagamentos.models import CobrancaFalsa, Pagamento
from pagamentos.servicos import (
    PedidoNaoAceitaCobranca,
    aprovar_pagamento,
    criar_cobranca_pix,
)
from pedidos.models import EstadoPedido, EventoPedido, Pedido
from tests.test_pagamentos import criar_pedido_simples, criar_unidade


def executar_simultaneamente(acao):
    inicio = Barrier(2)

    def executar():
        try:
            inicio.wait(timeout=5)
            return acao()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        chamadas = [executor.submit(executar) for _ in range(2)]
        return [chamada.result(timeout=10) for chamada in chamadas]


@pytest.mark.django_db(transaction=True)
def test_cobrancas_simultaneas_criam_uma_so_tentativa(monkeypatch):
    unidade = criar_unidade("conc-cobranca")
    pedido = criar_pedido_simples(unidade)
    criar_no_gateway = GatewayPixFalso.criar_cobranca

    def gateway_com_latencia(self, **dados):
        sleep(0.2)
        return criar_no_gateway(self, **dados)

    monkeypatch.setattr(GatewayPixFalso, "criar_cobranca", gateway_com_latencia)

    def cobrar():
        copia = Pedido.objetos.por_unidade(unidade).get(pk=pedido.pk)
        try:
            return criar_cobranca_pix(copia).estado
        except PedidoNaoAceitaCobranca:
            return "recusada"

    assert sorted(executar_simultaneamente(cobrar)) == ["pendente", "recusada"]
    assert Pagamento.objetos.por_unidade(unidade).count() == 1
    assert CobrancaFalsa.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_aprovacoes_simultaneas_confirmam_uma_so_vez():
    unidade = criar_unidade("conc-aprovacao")
    pagamento = criar_cobranca_pix(criar_pedido_simples(unidade))

    estados = executar_simultaneamente(lambda: aprovar_pagamento(pagamento.id).estado)

    assert estados == ["aprovado", "aprovado"]
    assert EventoPedido.objects.filter(tipo="pagamento_confirmado").count() == 1


@pytest.mark.django_db
def test_cobranca_rele_estado_persistido_do_pedido():
    unidade = criar_unidade("conc-estado")
    pedido = criar_pedido_simples(unidade)
    Pedido.objetos.por_unidade(unidade).filter(pk=pedido.pk).update(
        estado=EstadoPedido.CANCELADO
    )

    with pytest.raises(PedidoNaoAceitaCobranca):
        criar_cobranca_pix(pedido)

    assert not CobrancaFalsa.objects.exists()
