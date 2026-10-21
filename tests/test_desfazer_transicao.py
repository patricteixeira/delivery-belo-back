from datetime import UTC, datetime, timedelta

import pytest

from auditoria.models import EventoAuditoria
from mensagens.models import Contato
from pedidos.models import EstadoPedido, EventoPedido, TipoEntrega
from pedidos.servicos import (
    TransicaoPedidoInvalida,
    desfazer_transicao,
    obter_transicao_desfazivel,
)
from tests.test_api_cardapio_administrativo import (
    _cliente_autenticado,
    _obter_token_csrf,
    _requisicao_json,
)
from tests.test_saida_para_entrega import _criar_operador, _criar_pedido, _transicionar
from unidades.models import PapelUsuarioUnidade, Unidade

pytestmark = pytest.mark.django_db


@pytest.fixture
def unidade() -> Unidade:
    return Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )


@pytest.fixture
def atendente(unidade):
    return _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)


def _ultimo_evento(pedido) -> EventoPedido:
    return pedido.eventos.order_by("-id").first()


def _envelhecer(evento: EventoPedido, segundos: int) -> None:
    EventoPedido.objects.filter(pk=evento.pk).update(
        criado_em=evento.criado_em - timedelta(seconds=segundos)
    )


def _rota(pedido) -> str:
    return f"/api/administracao/unidades/bh/pedidos/{pedido.id}/desfazer-transicao/"


def test_desfazer_saida_volta_para_pronto(unidade, atendente):
    pedido = _criar_pedido(unidade, EstadoPedido.PRONTO, TipoEntrega.ENTREGA)
    _transicionar(pedido, EstadoPedido.SAIU_PARA_ENTREGA, atendente)
    evento = _ultimo_evento(pedido)

    desfeito = desfazer_transicao(
        pedido_id=pedido.id, unidade=unidade, evento_id=evento.id, ator=atendente
    )

    assert desfeito.estado == EstadoPedido.PRONTO
    registro = _ultimo_evento(pedido)
    assert registro.tipo == "transicao_desfeita"
    assert (registro.de_estado, registro.para_estado) == (
        EstadoPedido.SAIU_PARA_ENTREGA,
        EstadoPedido.PRONTO,
    )
    assert registro.detalhes == {"evento_desfeito": evento.id}
    assert registro.ator == atendente


def test_desfazer_depois_de_dez_segundos_e_recusado(unidade, atendente):
    pedido = _criar_pedido(unidade, EstadoPedido.PRONTO, TipoEntrega.ENTREGA)
    _transicionar(pedido, EstadoPedido.SAIU_PARA_ENTREGA, atendente)
    evento = _ultimo_evento(pedido)
    _envelhecer(evento, 11)
    cliente = _cliente_autenticado(atendente)
    token = _obter_token_csrf(cliente)

    resposta = _requisicao_json(
        cliente, "post", _rota(pedido), {"evento_id": evento.id}, token
    )

    assert resposta.status_code == 409
    assert resposta.json()["erro"]["codigo"] == "TRANSICAO_INVALIDA"
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.SAIU_PARA_ENTREGA


def test_desfazer_evento_que_nao_e_o_ultimo_e_recusado(unidade, atendente):
    pedido = _criar_pedido(unidade, EstadoPedido.EM_PREPARO, TipoEntrega.RETIRADA)
    _transicionar(pedido, EstadoPedido.PRONTO, atendente)
    pronto = _ultimo_evento(pedido)
    _transicionar(pedido, EstadoPedido.CONCLUIDO, atendente)

    with pytest.raises(TransicaoPedidoInvalida):
        desfazer_transicao(
            pedido_id=pedido.id, unidade=unidade, evento_id=pronto.id, ator=atendente
        )


def test_pronto_de_entrega_nao_e_desfazivel(unidade, atendente):
    pedido = _criar_pedido(unidade, EstadoPedido.EM_PREPARO, TipoEntrega.ENTREGA)
    _transicionar(pedido, EstadoPedido.PRONTO, atendente)

    assert obter_transicao_desfazivel(pedido) is None
    with pytest.raises(TransicaoPedidoInvalida):
        desfazer_transicao(
            pedido_id=pedido.id,
            unidade=unidade,
            evento_id=_ultimo_evento(pedido).id,
            ator=atendente,
        )


def test_fila_expoe_transicao_desfazivel_com_expiracao(unidade, atendente):
    pedido = _criar_pedido(unidade, EstadoPedido.EM_PREPARO, TipoEntrega.RETIRADA)
    _transicionar(pedido, EstadoPedido.PRONTO, atendente)
    evento = _ultimo_evento(pedido)
    cliente = _cliente_autenticado(atendente)

    fila = cliente.get("/api/administracao/unidades/bh/pedidos/").json()

    desfazivel = fila["pedidos"][0]["transicao_desfazivel"]
    assert desfazivel["evento_id"] == evento.id
    expira_em = datetime.fromisoformat(desfazivel["expira_em"])
    assert expira_em == evento.criado_em + timedelta(seconds=10)


def test_fila_sem_transicao_desfazivel_depois_do_prazo(unidade, atendente):
    pedido = _criar_pedido(unidade, EstadoPedido.EM_PREPARO, TipoEntrega.RETIRADA)
    _transicionar(pedido, EstadoPedido.PRONTO, atendente)
    _envelhecer(_ultimo_evento(pedido), 11)
    cliente = _cliente_autenticado(atendente)

    fila = cliente.get("/api/administracao/unidades/bh/pedidos/").json()

    assert fila["pedidos"][0]["transicao_desfazivel"] is None


def test_desfazer_fica_na_auditoria_como_alteracao(unidade, atendente):
    pedido = _criar_pedido(unidade, EstadoPedido.PRONTO, TipoEntrega.ENTREGA)
    _transicionar(pedido, EstadoPedido.SAIU_PARA_ENTREGA, atendente)
    evento = _ultimo_evento(pedido)
    cliente = _cliente_autenticado(atendente)
    token = _obter_token_csrf(cliente)

    resposta = _requisicao_json(
        cliente, "post", _rota(pedido), {"evento_id": evento.id}, token
    )

    assert resposta.status_code == 200
    assert resposta.json()["estado"] == EstadoPedido.PRONTO
    auditoria = EventoAuditoria.objetos.por_unidade(unidade).get()
    assert auditoria.acao == "alteracao"
    assert auditoria.recurso == "pedidos"
    assert auditoria.recurso_id == pedido.id


def _avisa_cliente(atendente) -> bool:
    cliente = _cliente_autenticado(atendente)
    fila = cliente.get("/api/administracao/unidades/bh/pedidos/").json()
    return fila["pedidos"][0]["transicao_desfazivel"]["avisa_cliente"]


def _ligar_contato(pedido, ultima_mensagem):
    contato = Contato.objetos.por_unidade(pedido.unidade).create(
        unidade=pedido.unidade,
        numero_e164="+5531999990001",
        primeiro_contato_em=ultima_mensagem,
        ultima_mensagem_cliente_em=ultima_mensagem,
    )
    pedido.contato_whatsapp = contato
    pedido.save(update_fields=["contato_whatsapp"])


def test_transicao_sem_whatsapp_nao_promete_aviso(unidade, atendente):
    pedido = _criar_pedido(unidade, EstadoPedido.EM_PREPARO, TipoEntrega.RETIRADA)
    _transicionar(pedido, EstadoPedido.PRONTO, atendente)

    assert _avisa_cliente(atendente) is False


def test_transicao_com_whatsapp_na_janela_avisa(unidade, atendente):
    pedido = _criar_pedido(unidade, EstadoPedido.EM_PREPARO, TipoEntrega.RETIRADA)
    _ligar_contato(pedido, datetime.now(UTC))
    _transicionar(pedido, EstadoPedido.PRONTO, atendente)

    assert _avisa_cliente(atendente) is True


def test_transicao_com_whatsapp_fora_da_janela_nao_promete_aviso(unidade, atendente):
    pedido = _criar_pedido(unidade, EstadoPedido.EM_PREPARO, TipoEntrega.RETIRADA)
    _ligar_contato(pedido, datetime.now(UTC) - timedelta(hours=25))
    _transicionar(pedido, EstadoPedido.PRONTO, atendente)

    assert _avisa_cliente(atendente) is False
