from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from rest_framework.test import APIClient

from cardapio.models import Produto
from mensagens.models import EstadoEnvio, MensagemEnviada, TipoMensagem
from mensagens.servicos import (
    calcular_previsao,
    enviar_aviso_estado,
    obter_ou_criar_contato,
)
from mensagens.tarefas import tarefa_enviar_aviso_estado
from pagamentos.models import MetodoPagamento, Pagamento
from pedidos.models import EstadoPedido, Pedido
from pedidos.servicos import desfazer_transicao, transicionar_pedido
from tests.apoio_whatsapp import ENDERECO_BH
from tests.test_saida_para_entrega import _criar_operador
from unidades.models import PapelUsuarioUnidade

pytestmark = pytest.mark.django_db
pytest_plugins = ["tests.apoio_whatsapp"]
BH = ZoneInfo("America/Sao_Paulo")


def _local(hora: int, minuto: int = 0, segundo: int = 0) -> datetime:
    # Sexta-feira, 25/09/2026, em Belo Horizonte.
    return datetime(2026, 9, 25, hora, minuto, segundo, tzinfo=BH)


@pytest.fixture
def ambiente(bh_whatsapp, relogio, settings):
    settings.AMBIENTE_HOMOLOGACAO = True
    contato = obter_ou_criar_contato(
        unidade=bh_whatsapp, numero="+5531999990001", momento=relogio.agora
    )
    contato.ultima_mensagem_cliente_em = relogio.agora
    contato.save()
    atendente = _criar_operador(bh_whatsapp, PapelUsuarioUnidade.ATENDENTE)
    return bh_whatsapp, contato, atendente


def _comprar(
    unidade, contato=None, tipo_entrega="retirada", cliente: APIClient | None = None
) -> Pedido:
    produto = Produto.objetos.por_unidade(unidade).get()
    dados = {
        "slug_unidade": "bh",
        "tipo_entrega": tipo_entrega,
        "cliente_nome": "Pessoa Teste",
        "cliente_telefone": "31999990001",
        "itens": [{"produto_id": produto.id, "quantidade": 2}],
        "chave_checkout": str(uuid4()),
    }
    if tipo_entrega == "entrega":
        dados["endereco"] = ENDERECO_BH
    resposta = (cliente or APIClient()).post("/api/pedidos/", dados, format="json")
    assert resposta.status_code == 201, resposta.json()
    pedido = Pedido.objetos.por_unidade(unidade).get(
        codigo_publico=resposta.json()["codigo_publico"]
    )
    if contato is not None:
        pedido.contato_whatsapp = contato
        pedido.save(update_fields=["contato_whatsapp"])
    return pedido


def _pagar(pedido: Pedido, capturar) -> None:
    with capturar(execute=True):
        resposta = APIClient().post(
            f"/api/unidades/bh/pedidos/{pedido.codigo_publico}/simular-pagamento/"
        )
    assert resposta.status_code == 200, resposta.json()


def _forcar_estado(pedido: Pedido, estado: str) -> None:
    Pedido.objetos.por_unidade(pedido.unidade).filter(pk=pedido.pk).update(
        estado=estado
    )


def _transicionar(pedido, para_estado, ator, capturar, executar=True):
    with capturar(execute=executar):
        return transicionar_pedido(
            pedido_id=pedido.id,
            unidade=pedido.unidade,
            para_estado=para_estado,
            ator=ator,
        )


def _enviadas(unidade) -> list[MensagemEnviada]:
    return list(MensagemEnviada.objetos.por_unidade(unidade).order_by("id"))


@pytest.mark.parametrize(
    ("metodo", "rotulo"),
    [
        (MetodoPagamento.PIX, "Pix"),
        (MetodoPagamento.CARTAO_CREDITO, "Cartão de crédito"),
    ],
)
def test_pagamento_aprovado_envia_comprovante_e_resumo(
    ambiente, django_capture_on_commit_callbacks, metodo, rotulo
):
    unidade, contato, _ = ambiente
    pedido = _comprar(unidade, contato)
    cobranca = Pagamento.objetos.por_unidade(unidade).get(pedido=pedido)
    cobranca.metodo = metodo
    cobranca.save(update_fields=["metodo"])

    _pagar(pedido, django_capture_on_commit_callbacks)

    pagamento, resumo = _enviadas(unidade)
    assert pagamento.tipo == TipoMensagem.PAGAMENTO_CONFIRMADO
    assert pagamento.texto == (
        "*Pagamento confirmado.*\n"
        f"R$ 20,00 · {rotulo} · 12h\n"
        f"comprovante {cobranca.identificador_gateway}\n"
        "_ambiente de testes · nenhum valor foi cobrado_"
    )
    assert resumo.tipo == TipoMensagem.RESUMO_PEDIDO
    assert resumo.texto == (
        f"*Seu pedido {pedido.numero}*\n"
        "2× Espresso · 20,00\n\n"  # noqa: RUF001
        "Fica pronto por volta de *12h20*.\n"
        f"Acompanhe por aqui: https://belo.teste/bh/pedido/{pedido.codigo_publico}\n"
        "— equipe Belô BH."
    )
    assert {m.pedido_id for m in (pagamento, resumo)} == {pedido.id}


def test_pedido_sem_contato_nao_gera_mensagem(
    ambiente, django_capture_on_commit_callbacks
):
    unidade, _, _ = ambiente
    pedido = _comprar(unidade)

    _pagar(pedido, django_capture_on_commit_callbacks)

    assert _enviadas(unidade) == []


def test_previsao_arredonda_para_cinco_minutos(
    ambiente, relogio, django_capture_on_commit_callbacks
):
    unidade, contato, _ = ambiente
    pedido = _comprar(unidade, contato, tipo_entrega="entrega")
    relogio.agora = _local(11, 52, 30)

    _pagar(pedido, django_capture_on_commit_callbacks)

    assert calcular_previsao(pedido).astimezone(BH) == _local(12, 35)


def test_pronto_de_retirada_avisa_o_cliente(
    ambiente, django_capture_on_commit_callbacks
):
    unidade, contato, atendente = ambiente
    pedido = _comprar(unidade, contato)
    _pagar(pedido, django_capture_on_commit_callbacks)
    _forcar_estado(pedido, EstadoPedido.EM_PREPARO)

    _transicionar(
        pedido, EstadoPedido.PRONTO, atendente, django_capture_on_commit_callbacks
    )

    aviso = _enviadas(unidade)[-1]
    assert aviso.tipo == TipoMensagem.PRONTO_RETIRADA
    assert aviso.texto == (
        f"*Seu pedido {pedido.numero} está pronto.*\n"
        "Pode vir buscar na Rua Sergipe, 1329.\n"
        "— equipe Belô BH."
    )


def test_pronto_de_entrega_nao_avisa(ambiente, django_capture_on_commit_callbacks):
    unidade, contato, atendente = ambiente
    pedido = _comprar(unidade, contato, tipo_entrega="entrega")
    _pagar(pedido, django_capture_on_commit_callbacks)
    _forcar_estado(pedido, EstadoPedido.EM_PREPARO)

    _transicionar(
        pedido, EstadoPedido.PRONTO, atendente, django_capture_on_commit_callbacks
    )

    assert [m.tipo for m in _enviadas(unidade)] == [
        TipoMensagem.PAGAMENTO_CONFIRMADO,
        TipoMensagem.RESUMO_PEDIDO,
    ]


def test_saida_avisa_com_previsao(
    ambiente, relogio, django_capture_on_commit_callbacks
):
    unidade, contato, atendente = ambiente
    pedido = _comprar(unidade, contato, tipo_entrega="entrega")
    _pagar(pedido, django_capture_on_commit_callbacks)
    _forcar_estado(pedido, EstadoPedido.PRONTO)
    relogio.agora = _local(12, 25)

    _transicionar(
        pedido,
        EstadoPedido.SAIU_PARA_ENTREGA,
        atendente,
        django_capture_on_commit_callbacks,
    )

    aviso = _enviadas(unidade)[-1]
    assert aviso.tipo == TipoMensagem.SAIU_PARA_ENTREGA
    assert aviso.texto == (
        "*Saiu para entrega.*\n"
        f"O {pedido.numero} está a caminho e chega por volta de 12h40.\n"
        "— equipe Belô BH."
    )


def test_saida_atrasada_avisa_sem_horario(
    ambiente, relogio, django_capture_on_commit_callbacks
):
    unidade, contato, atendente = ambiente
    pedido = _comprar(unidade, contato, tipo_entrega="entrega")
    _pagar(pedido, django_capture_on_commit_callbacks)
    _forcar_estado(pedido, EstadoPedido.PRONTO)
    relogio.agora = _local(13, 5)

    _transicionar(
        pedido,
        EstadoPedido.SAIU_PARA_ENTREGA,
        atendente,
        django_capture_on_commit_callbacks,
    )

    assert _enviadas(unidade)[-1].texto == (
        f"*Saiu para entrega.*\nO {pedido.numero} está a caminho.\n— equipe Belô BH."
    )


@pytest.mark.parametrize(
    ("tipo_entrega", "estado_anterior", "situacao", "despedida"),
    [
        (
            "retirada",
            EstadoPedido.PRONTO,
            "retirado",
            "Que bom receber você aqui na Savassi. Até a próxima.",
        ),
        (
            "entrega",
            EstadoPedido.SAIU_PARA_ENTREGA,
            "entregue",
            "A gente agradece por escolher o Belô. Bom apetite.",
        ),
    ],
)
def test_conclusao_avisa_uma_vez_com_texto_proprio(
    ambiente,
    django_capture_on_commit_callbacks,
    tipo_entrega,
    estado_anterior,
    situacao,
    despedida,
):
    unidade, contato, atendente = ambiente
    pedido = _comprar(unidade, contato, tipo_entrega=tipo_entrega)
    _pagar(pedido, django_capture_on_commit_callbacks)
    _forcar_estado(pedido, estado_anterior)

    _transicionar(
        pedido, EstadoPedido.CONCLUIDO, atendente, django_capture_on_commit_callbacks
    )
    assert len(_enviadas(unidade)) == 3
    evento = pedido.eventos.get(para_estado=EstadoPedido.CONCLUIDO)
    enviar_aviso_estado(pedido.id, evento.id)

    avisos = _enviadas(unidade)
    assert len(avisos) == 3
    aviso = avisos[-1]
    assert aviso.tipo == TipoMensagem.PEDIDO_CONCLUIDO
    assert aviso.estado == EstadoEnvio.ENVIADA
    assert aviso.texto == (
        f"*Pedido {pedido.numero} {situacao}.*\n\n{despedida}\n— equipe Belô BH."
    )


def test_conclusao_respeita_a_janela_de_atendimento(
    ambiente, relogio, django_capture_on_commit_callbacks
):
    unidade, contato, atendente = ambiente
    pedido = _comprar(unidade, contato)
    _pagar(pedido, django_capture_on_commit_callbacks)
    _forcar_estado(pedido, EstadoPedido.PRONTO)
    relogio.agora += timedelta(hours=24)

    _transicionar(
        pedido, EstadoPedido.CONCLUIDO, atendente, django_capture_on_commit_callbacks
    )

    aviso = _enviadas(unidade)[-1]
    assert aviso.estado == EstadoEnvio.FORA_DA_JANELA
    assert aviso.tipo == TipoMensagem.PEDIDO_CONCLUIDO
    assert not aviso.identificador_externo


def test_desfazer_antes_do_envio_cancela_o_aviso(
    ambiente, django_capture_on_commit_callbacks
):
    unidade, contato, atendente = ambiente
    pedido = _comprar(unidade, contato, tipo_entrega="entrega")
    _pagar(pedido, django_capture_on_commit_callbacks)
    _forcar_estado(pedido, EstadoPedido.PRONTO)
    _transicionar(
        pedido,
        EstadoPedido.SAIU_PARA_ENTREGA,
        atendente,
        django_capture_on_commit_callbacks,
        executar=False,
    )
    evento = pedido.eventos.order_by("-id").first()
    desfazer_transicao(
        pedido_id=pedido.id, unidade=unidade, evento_id=evento.id, ator=atendente
    )

    enviar_aviso_estado(pedido.id, evento.id)

    assert TipoMensagem.SAIU_PARA_ENTREGA not in [m.tipo for m in _enviadas(unidade)]


def test_aviso_agendado_com_dez_segundos(
    ambiente, monkeypatch, django_capture_on_commit_callbacks
):
    unidade, contato, atendente = ambiente
    pedido = _comprar(unidade, contato)
    _pagar(pedido, django_capture_on_commit_callbacks)
    _forcar_estado(pedido, EstadoPedido.EM_PREPARO)
    agendamentos = []
    monkeypatch.setattr(
        tarefa_enviar_aviso_estado,
        "apply_async",
        lambda **opcoes: agendamentos.append(opcoes),
    )

    _transicionar(
        pedido, EstadoPedido.PRONTO, atendente, django_capture_on_commit_callbacks
    )

    evento = pedido.eventos.order_by("-id").first()
    assert agendamentos == [
        {"kwargs": {"pedido_id": pedido.id, "evento_id": evento.id}, "countdown": 10}
    ]


def test_segundo_pronto_depois_de_troca_avisa_de_novo(
    ambiente, django_capture_on_commit_callbacks
):
    unidade, contato, atendente = ambiente
    pedido = _comprar(unidade, contato)
    _pagar(pedido, django_capture_on_commit_callbacks)
    _forcar_estado(pedido, EstadoPedido.EM_PREPARO)
    _transicionar(
        pedido, EstadoPedido.PRONTO, atendente, django_capture_on_commit_callbacks
    )
    # Uma troca acordada reabre o preparo (D-035).
    _forcar_estado(pedido, EstadoPedido.EM_PREPARO)

    _transicionar(
        pedido, EstadoPedido.PRONTO, atendente, django_capture_on_commit_callbacks
    )

    assert [m.tipo for m in _enviadas(unidade)].count(TipoMensagem.PRONTO_RETIRADA) == 2
