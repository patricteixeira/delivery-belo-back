from unittest.mock import Mock

import pytest

from contas.models import Usuario
from pagamentos.models import EstadoPagamento
from pagamentos.servicos import (
    TransicaoPagamentoInvalida,
    aprovar_pagamento,
    criar_cobranca_pix,
    solicitar_estorno,
)
from pedidos.models import EstadoPedido, EventoPedido
from pedidos.servicos import PermissaoOperacionalNegada
from tests.test_pagamentos import criar_pedido_simples, criar_unidade
from unidades.models import PapelUsuarioUnidade, VinculoUsuarioUnidade


def criar_ator(unidade, papel=PapelUsuarioUnidade.GERENTE_UNIDADE):
    ator = Usuario.objects.create_user(username="gerente", password=None)
    VinculoUsuarioUnidade.objects.create(usuario=ator, unidade=unidade, papel=papel)
    return ator


@pytest.fixture
def pagamento_aprovado():
    unidade = criar_unidade("estorno")
    pagamento = criar_cobranca_pix(criar_pedido_simples(unidade))
    return aprovar_pagamento(pagamento.id)


@pytest.mark.django_db
def test_estorno_so_carimba_depois_do_gateway_e_preserva_aprovacao(pagamento_aprovado):
    pagamento = pagamento_aprovado
    ator = criar_ator(pagamento.unidade)

    resultado = solicitar_estorno(pagamento.id, ator=ator)

    assert resultado.estado == EstadoPagamento.ESTORNADO
    assert resultado.estornado_em is not None
    assert resultado.aprovado_em == pagamento.aprovado_em


@pytest.mark.django_db
def test_estorno_pos_conclusao_preserva_pedido_e_audita_uma_vez(pagamento_aprovado):
    pagamento = pagamento_aprovado
    pedido = pagamento.pedido
    pedido.estado = EstadoPedido.CONCLUIDO
    pedido.save(update_fields=["estado"])
    ator = criar_ator(pagamento.unidade)

    solicitar_estorno(pagamento.id, ator=ator)
    solicitar_estorno(pagamento.id, ator=ator)

    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONCLUIDO
    evento = EventoPedido.objects.get(tipo="estorno_pos_conclusao")
    assert evento.ator == ator
    assert evento.detalhes["valor"] == "50.00"


@pytest.mark.django_db
def test_falha_no_gateway_preserva_pagamento_aprovado(pagamento_aprovado, monkeypatch):
    ator = criar_ator(pagamento_aprovado.unidade)
    gateway = Mock()
    gateway.solicitar_estorno.side_effect = TimeoutError("Provedor indisponível")
    monkeypatch.setattr("pagamentos.servicos.obter_gateway", lambda: gateway)

    with pytest.raises(TimeoutError):
        solicitar_estorno(pagamento_aprovado.id, ator=ator)

    pagamento_aprovado.refresh_from_db()
    assert pagamento_aprovado.estado == EstadoPagamento.APROVADO
    assert pagamento_aprovado.estornado_em is None
    assert not EventoPedido.objects.filter(tipo__startswith="estorno").exists()


@pytest.mark.django_db
@pytest.mark.parametrize("acesso", ["atendente", "outra_unidade", "inativo", "ausente"])
def test_estorno_exige_gestor_ativo_da_unidade(pagamento_aprovado, acesso):
    unidade = pagamento_aprovado.unidade
    if acesso == "outra_unidade":
        unidade = criar_unidade("outra")
    papel = (
        PapelUsuarioUnidade.ATENDENTE
        if acesso == "atendente"
        else PapelUsuarioUnidade.GERENTE_UNIDADE
    )
    ator = criar_ator(unidade, papel)
    if acesso == "inativo":
        ator.is_active = False
        ator.save(update_fields=["is_active"])

    with pytest.raises(PermissaoOperacionalNegada):
        solicitar_estorno(
            pagamento_aprovado.id, ator=None if acesso == "ausente" else ator
        )


@pytest.mark.django_db
def test_pagamento_pendente_nao_aceita_estorno():
    unidade = criar_unidade("pendente")
    pagamento = criar_cobranca_pix(criar_pedido_simples(unidade))

    with pytest.raises(TransicaoPagamentoInvalida):
        solicitar_estorno(pagamento.id, ator=criar_ator(unidade))
