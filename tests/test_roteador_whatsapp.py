import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mensagens.canal import CanalWhatsappFalso, serializar_entrada
from mensagens.models import MensagemEnviada, MensagemRecebida, TipoMensagem
from mensagens.servicos import registrar_mensagem_recebida
from mensagens.tarefas import processar_mensagem_recebida
from tests.apoio_whatsapp import entrada

pytestmark = pytest.mark.django_db
pytest_plugins = ["tests.apoio_whatsapp"]
BH = ZoneInfo("America/Sao_Paulo")


def _local(dia: int, hora: int, minuto: int = 0) -> datetime:
    # 25/09/2026 é uma sexta-feira.
    return datetime(2026, 9, dia, hora, minuto, tzinfo=BH)


def _receber(unidade, texto="boa tarde", **opcoes) -> None:
    registrar_mensagem_recebida(unidade=unidade, entrada=entrada(texto=texto, **opcoes))


def _enviadas(unidade) -> list[MensagemEnviada]:
    return list(MensagemEnviada.objetos.por_unidade(unidade).order_by("id"))


def test_primeira_mensagem_recebe_saudacao_com_link(bh_whatsapp):
    _receber(bh_whatsapp, "boa tarde! vcs entregam?")

    [saudacao] = _enviadas(bh_whatsapp)
    assert saudacao.tipo == TipoMensagem.SAUDACAO
    assert saudacao.texto.startswith("Boa tarde! Que bom ter você por aqui.")
    assert "https://belo.teste/bh/identificar#cliente=" in saudacao.texto
    assert saudacao.contato.numero_e164 == "+5531999990001"


def test_cada_mensagem_distinta_do_cliente_recebe_cardapio(bh_whatsapp, relogio):
    for texto in ("oi", "bom dia", "vcs entregam?"):
        _receber(bh_whatsapp, texto)
        relogio.avancar(seconds=5)

    assert [m.tipo for m in _enviadas(bh_whatsapp)] == [
        TipoMensagem.SAUDACAO,
        TipoMensagem.SAUDACAO,
        TipoMensagem.SAUDACAO,
    ]


@pytest.mark.parametrize("minutos", [0, 1, 120])
def test_novo_oi_recebe_cardapio_sem_espera(bh_whatsapp, relogio, minutos):
    _receber(bh_whatsapp, "oi")
    relogio.avancar(minutes=minutos)

    _receber(bh_whatsapp, "oi")

    respostas = _enviadas(bh_whatsapp)
    assert [m.tipo for m in respostas] == [TipoMensagem.SAUDACAO] * 2
    assert all("/bh/identificar#cliente=" in m.texto for m in respostas)


@pytest.mark.parametrize(
    "texto",
    [
        "OLÁ!",
        "Oiii 👋",
        "Bom dia, tudo bem?",
        "Oi de novo",
        "Boa noite!",
        "cardápio",
        "Menu, por favor",
        "Pode me enviar o cardápio?",
        "Quero fazer um pedido",
        "Oi! Gostaria de fazer um pedido.",
        "oi boa noite fazer pedido",
        "fazer pedido",
        "qro fzr pedidu",
        "um café e pão de queijo",
        "👋",
        "",
    ],
)
def test_saudacao_ou_pedido_de_cardapio_retoma_a_compra(bh_whatsapp, relogio, texto):
    _receber(bh_whatsapp, "oi")
    relogio.avancar(minutes=1)

    _receber(bh_whatsapp, texto)

    assert [m.tipo for m in _enviadas(bh_whatsapp)] == [TipoMensagem.SAUDACAO] * 2


@pytest.mark.parametrize(
    "texto",
    [
        "Meu pedido está atrasado",
        "Já paguei",
        "O cardápio está com o preço errado",
        "Oi Ju",
    ],
)
def test_texto_livre_recebe_cardapio_sem_confirmar_pagamento_por_mensagem(
    bh_whatsapp, relogio, texto
):
    _receber(bh_whatsapp, "oi")
    relogio.avancar(minutes=1)

    _receber(bh_whatsapp, texto)

    assert [m.tipo for m in _enviadas(bh_whatsapp)] == [TipoMensagem.SAUDACAO] * 2


def test_mensagem_repetida_nao_gera_segunda_resposta(bh_whatsapp):
    _receber(bh_whatsapp, identificador="wamid.repetida")
    _receber(bh_whatsapp, identificador="wamid.repetida")

    assert len(_enviadas(bh_whatsapp)) == 1
    assert MensagemRecebida.objetos.por_unidade(bh_whatsapp).count() == 1


def test_reentrega_do_segundo_oi_nao_duplica_resposta(bh_whatsapp):
    _receber(bh_whatsapp, "oi", identificador="wamid.primeiro")
    _receber(bh_whatsapp, "oi", identificador="wamid.segundo")
    _receber(bh_whatsapp, "oi", identificador="wamid.segundo")

    assert len(_enviadas(bh_whatsapp)) == 2
    assert MensagemRecebida.objetos.por_unidade(bh_whatsapp).count() == 2


def test_saudacao_considera_horario_atual_ao_retomar(bh_whatsapp, relogio):
    _receber(bh_whatsapp)
    relogio.agora = _local(25, 18, 1)
    _receber(bh_whatsapp, "boa noite")

    saudacoes = _enviadas(bh_whatsapp)
    assert len(saudacoes) == 2
    assert saudacoes[1].texto.startswith("Boa noite!")


def test_novo_oi_com_a_casa_fechada_reenvia_cardapio_e_abertura(bh_whatsapp, relogio):
    relogio.agora = _local(25, 23, 30)
    _receber(bh_whatsapp, "oi")
    relogio.avancar(minutes=2)

    _receber(bh_whatsapp, "oi")

    respostas = _enviadas(bh_whatsapp)
    assert [m.tipo for m in respostas] == [TipoMensagem.SAUDACAO_FECHADA] * 2
    assert all("amanhã às 8h" in m.texto for m in respostas)


def test_casa_fechada_recebe_saudacao_fechada(bh_whatsapp, relogio):
    relogio.agora = _local(25, 23, 30)

    _receber(bh_whatsapp, "boa noite")

    [saudacao] = _enviadas(bh_whatsapp)
    assert saudacao.tipo == TipoMensagem.SAUDACAO_FECHADA
    assert "volta a receber pedidos amanhã às 8h." in saudacao.texto
    assert "/bh/identificar#cliente=" in saudacao.texto


def test_casa_fechada_sempre_retorna_cardapio_com_reabertura(bh_whatsapp, relogio):
    relogio.agora = _local(25, 21, 50)
    _receber(bh_whatsapp, "oi")  # aberta: saudação
    relogio.agora = _local(25, 23, 40)
    _receber(bh_whatsapp, "esqueceram meu refrigerante")
    relogio.agora = _local(25, 23, 50)
    _receber(bh_whatsapp, "alguém aí?")
    relogio.agora = _local(26, 21, 0)
    _receber(bh_whatsapp, "oi de novo")  # retomada explícita, aberta: saudação
    relogio.agora = _local(26, 23, 30)
    _receber(bh_whatsapp, "e agora?")

    assert [m.tipo for m in _enviadas(bh_whatsapp)] == [
        TipoMensagem.SAUDACAO,
        TipoMensagem.SAUDACAO_FECHADA,
        TipoMensagem.SAUDACAO_FECHADA,
        TipoMensagem.SAUDACAO,
        TipoMensagem.SAUDACAO_FECHADA,
    ]
    assert "amanhã às 8h" in _enviadas(bh_whatsapp)[1].texto
    assert "/bh/identificar#cliente=" in _enviadas(bh_whatsapp)[2].texto


def test_pergunta_do_cliente_nao_fica_sem_retorno(bh_whatsapp, relogio):
    _receber(bh_whatsapp)
    relogio.avancar(minutes=1)
    _receber(bh_whatsapp, "tem opção sem lactose?")

    assert len(_enviadas(bh_whatsapp)) == 2


def test_eco_da_equipe_nao_responde_mas_cliente_seguinte_recebe_cardapio(
    bh_whatsapp, relogio
):
    _receber(bh_whatsapp, "Oi, aqui é a Ju do Belô.", eco=True)
    assert _enviadas(bh_whatsapp) == []
    relogio.avancar(minutes=5)
    _receber(bh_whatsapp, "oi Ju")

    assert [m.tipo for m in _enviadas(bh_whatsapp)] == [TipoMensagem.SAUDACAO]


def test_cliente_pode_pedir_cardapio_depois_de_mensagem_da_equipe(bh_whatsapp, relogio):
    _receber(bh_whatsapp, "Oi, aqui é a Ju do Belô.", eco=True)
    relogio.avancar(minutes=1)

    _receber(bh_whatsapp, "menu")

    assert [m.tipo for m in _enviadas(bh_whatsapp)] == [TipoMensagem.SAUDACAO]


def test_eco_com_pedido_de_cardapio_nao_dispara_bot(bh_whatsapp):
    _receber(bh_whatsapp, "cardápio", eco=True)

    assert _enviadas(bh_whatsapp) == []


def test_codigo_de_vinculo_tem_prioridade_sobre_saudacao(bh_whatsapp):
    _receber(bh_whatsapp, "Oi, código ABCDEFGH")

    assert [m.tipo for m in _enviadas(bh_whatsapp)] == [TipoMensagem.CODIGO_INVALIDO]


def test_mensagem_vazia_recebe_saudacao(bh_whatsapp):
    _receber(bh_whatsapp, "")

    assert [m.tipo for m in _enviadas(bh_whatsapp)] == [TipoMensagem.SAUDACAO]


def test_tarefa_processa_entrada_serializada(bh_whatsapp):
    processar_mensagem_recebida.delay(
        bh_whatsapp.id, serializar_entrada(entrada(texto="oi"))
    )

    assert [m.tipo for m in _enviadas(bh_whatsapp)] == [TipoMensagem.SAUDACAO]


def test_saudacao_nao_guarda_o_codigo_do_link_no_banco(bh_whatsapp, monkeypatch):
    enviados: list[str] = []
    original = CanalWhatsappFalso.enviar_texto

    def espiar(canal, numero_e164, texto):
        enviados.append(texto)
        return original(canal, numero_e164, texto)

    monkeypatch.setattr(CanalWhatsappFalso, "enviar_texto", espiar)

    _receber(bh_whatsapp)

    [saudacao] = _enviadas(bh_whatsapp)
    codigo = re.search(r"#cliente=([A-Za-z0-9_-]{43})", enviados[0]).group(1)
    assert codigo not in saudacao.texto
    assert "https://belo.teste/bh/identificar#cliente=…" in saudacao.texto
