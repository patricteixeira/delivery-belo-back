import io
import json
from decimal import Decimal
from urllib.error import HTTPError
from uuid import UUID

import pytest


def test_cota_um_endereco_sem_solicitar_entregador(monkeypatch):
    from pedidos import ifood_sob_demanda

    respostas = iter(
        [
            {"accessToken": "token-teste", "expiresIn": 21600},
            {
                "id": "f75ba3c0-29a1-44cb-8d63-2c51b2fae93a",
                "expirationAt": "2026-12-14T15:00:00Z",
                "distance": 3800,
                "quote": {"netValue": 12.35},
                "deliveryTime": {"min": 1200, "max": 1800},
            },
        ]
    )
    requisicoes = []

    def responder(requisicao):
        requisicoes.append(requisicao)
        return json.loads(json.dumps(next(respostas)), parse_float=Decimal)

    monkeypatch.setattr(ifood_sob_demanda, "_enviar", responder)
    loja = UUID("f75ba3c0-29a1-44cb-8d63-2c51b2fae93b")
    cliente = ifood_sob_demanda.SobDemandaIfood(loja, "app-teste", "segredo-teste")
    cotacao = cliente.cotar(latitude=-19.94, longitude=-43.93)

    autenticacao, consulta = requisicoes
    assert autenticacao.get_method() == "POST"
    assert b"grantType=client_credentials" in autenticacao.data
    assert consulta.get_method() == "GET"
    assert consulta.full_url.endswith(
        f"/merchants/{loja}/deliveryAvailabilities?latitude=-19.94&longitude=-43.93"
    )
    assert consulta.get_header("Authorization") == "Bearer token-teste"
    assert cotacao.valor == Decimal("12.35")
    assert cotacao.distancia_metros == 3800
    assert cotacao.prazo_maximo_segundos == 1800
    assert str(cotacao.identificador) == "f75ba3c0-29a1-44cb-8d63-2c51b2fae93a"


def test_informa_quando_ifood_esta_sem_entregador(monkeypatch):
    from pedidos import ifood_sob_demanda

    def responder(requisicao):
        if requisicao.get_method() == "POST":
            return {"accessToken": "token-teste", "expiresIn": 21600}
        corpo = {"error": {"code": "UnavailableFleet", "message": "texto externo"}}
        raise HTTPError("", 400, "", {}, io.BytesIO(json.dumps(corpo).encode()))

    monkeypatch.setattr(ifood_sob_demanda, "_enviar", responder)
    loja = UUID("f75ba3c0-29a1-44cb-8d63-2c51b2fae93b")
    cliente = ifood_sob_demanda.SobDemandaIfood(loja, "app-teste", "segredo-teste")
    with pytest.raises(
        ifood_sob_demanda.EntregaIfoodIndisponivel, match="entregadores"
    ):
        cliente.cotar(latitude=-19.94, longitude=-43.93)


def test_diagnostico_pede_configuracao_antes_de_consultar(monkeypatch):
    from django.core.management import call_command
    from django.core.management.base import CommandError

    monkeypatch.delenv("IFOOD_LOJA_ID", raising=False)
    monkeypatch.delenv("IFOOD_APLICATIVO_ID", raising=False)
    monkeypatch.delenv("IFOOD_APLICATIVO_SEGREDO", raising=False)
    with pytest.raises(CommandError, match="Credenciais do iFood"):
        call_command("cotar_entrega_ifood", "-19.94", "-43.93")


def test_solicita_entrega_e_retorna_o_rastreio(monkeypatch):
    from pedidos import ifood_sob_demanda

    requisicoes = []

    def responder(requisicao):
        requisicoes.append(requisicao)
        if requisicao.full_url.endswith("/oauth/token"):
            return {"accessToken": "token-teste"}
        return {
            "id": "522e4d7e-0ce1-44f3-8cc7-73a9f190a5e8",
            "trackingUrl": (
                "https://meupedido.ifood.com.br/522e4d7e-0ce1-44f3-8cc7-73a9f190a5e8"
            ),
        }

    monkeypatch.setattr(ifood_sob_demanda, "_enviar", responder)
    loja = UUID("f75ba3c0-29a1-44cb-8d63-2c51b2fae93b")
    cliente = ifood_sob_demanda.SobDemandaIfood(loja, "app-teste", "segredo-teste")
    pedido = {"delivery": {"quoteId": "f75ba3c0-29a1-44cb-8d63-2c51b2fae93a"}}

    entrega = cliente.solicitar_entrega(pedido)

    requisicao = requisicoes[-1]
    assert requisicao.get_method() == "POST"
    assert requisicao.full_url.endswith(f"/merchants/{loja}/orders")
    assert json.loads(requisicao.data) == pedido
    assert requisicao.get_header("Authorization") == "Bearer token-teste"
    assert str(entrega.identificador) == "522e4d7e-0ce1-44f3-8cc7-73a9f190a5e8"
    assert entrega.link_rastreio.startswith("https://meupedido.ifood.com.br/")


def test_timeout_ao_solicitar_entrega_nao_dispara_segunda_corrida(monkeypatch):
    from pedidos import ifood_sob_demanda

    registros = []

    def responder(requisicao):
        if requisicao.full_url.endswith("/oauth/token"):
            return {"accessToken": "token-teste"}
        registros.append(requisicao)
        raise TimeoutError

    monkeypatch.setattr(ifood_sob_demanda, "_enviar", responder)
    loja = UUID("f75ba3c0-29a1-44cb-8d63-2c51b2fae93b")
    cliente = ifood_sob_demanda.SobDemandaIfood(loja, "app-teste", "segredo-teste")
    with pytest.raises(ifood_sob_demanda.SolicitacaoIfoodSemConfirmacao):
        cliente.solicitar_entrega(
            {"delivery": {"quoteId": "f75ba3c0-29a1-44cb-8d63-2c51b2fae93a"}}
        )
    assert len(registros) == 1


@pytest.fixture
def operacoes(monkeypatch):
    from pedidos import ifood_sob_demanda

    requisicoes = []
    respostas = []

    def enviar(requisicao):
        requisicoes.append(requisicao)
        if requisicao.full_url.endswith("/oauth/token"):
            return {"accessToken": "temporario", "expiresIn": 3600}
        resposta = respostas.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    monkeypatch.setattr(ifood_sob_demanda, "_enviar", enviar)
    loja = UUID("eed16b8e-39ad-4347-b272-ecc65c9b954d")
    cliente = ifood_sob_demanda.SobDemandaIfood(loja, "teste-operacoes", "teste")
    return cliente, loja, requisicoes, respostas


def test_cancelamento_consulta_motivo_real_e_reutiliza_token(operacoes):
    cliente, pedido, requisicoes, respostas = operacoes
    respostas.extend([[{"cancelCodeId": "818", "description": "Sem estoque"}], None])
    motivos = cliente.motivos_cancelamento(pedido)
    assert motivos == [{"codigo": 818, "descricao": "Sem estoque"}]
    cliente.cancelar(pedido, motivos[0], "chave-da-operacao")
    _, lista, envio = requisicoes
    assert lista.full_url.endswith(
        f"/shipping/v1.0/orders/{pedido}/cancellationReasons"
    )
    assert envio.full_url.endswith(f"/shipping/v1.0/orders/{pedido}/cancel")
    assert envio.get_header("Idempotency-key") == "chave-da-operacao"
    assert json.loads(envio.data) == {
        "reason": "Sem estoque",
        "cancellationCode": "818",
    }


@pytest.mark.parametrize(("aceitar", "verbo"), [(True, "accept"), (False, "deny")])
def test_responde_mudanca_sem_enviar_outro_endereco(operacoes, aceitar, verbo):
    cliente, pedido, requisicoes, respostas = operacoes
    respostas.append(None)
    cliente.responder_endereco(pedido, aceitar, "uma-decisao")
    envio = requisicoes[-1]
    assert envio.get_method() == "POST"
    assert envio.full_url.endswith(f"/orders/{pedido}/{verbo}DeliveryAddressChange")
    assert envio.get_header("Idempotency-key") == "uma-decisao"


def _detalhes_pos(cliente, pedido, codigo="0012"):
    return {
        "id": str(pedido),
        "merchant": {"id": str(cliente.loja)},
        "delivery": {"deliveredBy": "IFOOD", "pickupCode": codigo},
    }


def test_coleta_pos_confere_detalhes_atuais_sem_enviar_codigo(operacoes):
    cliente, pedido, requisicoes, respostas = operacoes
    respostas.extend(
        [_detalhes_pos(cliente, pedido, codigo) for codigo in ("0011", "0012", "0012")]
    )
    assert cliente.exige_codigo_coleta(pedido)
    assert not cliente.validar_coleta(pedido, "0011")
    assert cliente.validar_coleta(pedido, "0012")
    assert len(requisicoes) == 4
    for consulta in requisicoes[1:]:
        assert consulta.get_method() == "GET"
        assert consulta.full_url.endswith(f"/order/v1.0/orders/{pedido}")
        assert consulta.data is None


def test_consulta_repete_falha_temporaria_mas_nao_duplica_acao(operacoes):
    from pedidos.ifood_sob_demanda import SolicitacaoIfoodSemConfirmacao

    cliente, pedido, requisicoes, respostas = operacoes
    respostas.extend([TimeoutError(), None, TimeoutError()])
    assert cliente.motivos_cancelamento(pedido) == []
    with pytest.raises(SolicitacaoIfoodSemConfirmacao):
        cliente.responder_endereco(pedido, True, "decisao")
    assert len(requisicoes) == 4


@pytest.mark.parametrize("acao", ["cotacao", "entrega", "confirmacao"])
def test_token_rejeitado_e_renovado_na_proxima_consulta(operacoes, acao):
    from pedidos.ifood_sob_demanda import EntregaIfoodIndisponivel

    cliente, _, requisicoes, respostas = operacoes
    respostas.extend([HTTPError("teste", 401, "expirou", {}, io.BytesIO()), []])
    chamadas = {
        "cotacao": lambda: cliente.cotar(latitude=0, longitude=0),
        "entrega": lambda: cliente.solicitar_entrega({}),
        "confirmacao": lambda: cliente.confirmar_eventos(["evento"]),
    }
    with pytest.raises(EntregaIfoodIndisponivel):
        chamadas[acao]()
    assert cliente.consultar_eventos() == []
    assert len([r for r in requisicoes if r.full_url.endswith("/oauth/token")]) == 2


def test_registra_latencia_e_resultado_sem_corpo_ou_credenciais(operacoes, caplog):
    from pedidos.ifood_sob_demanda import EntregaIfoodIndisponivel

    cliente, pedido, _, respostas = operacoes
    caplog.set_level("INFO", logger="pedidos.ifood_sob_demanda")
    respostas.extend(
        [
            _detalhes_pos(cliente, pedido, "056783"),
            HTTPError("teste", 403, "privado", {}, io.BytesIO()),
        ]
    )
    assert cliente.validar_coleta(pedido, "056783")
    with pytest.raises(EntregaIfoodIndisponivel):
        cliente.consultar_eventos()
    assert "operacao=validar_coleta resultado=sucesso duracao_ms=" in caplog.text
    assert "operacao=consultar_eventos resultado=falha duracao_ms=" in caplog.text
    assert "temporario" not in caplog.text
    assert "056783" not in caplog.text
    assert "privado" not in caplog.text


@pytest.mark.parametrize(
    "dados",
    [
        {"id": "outro-pedido"},
        {"merchant": {"id": "outra-loja"}},
        {"delivery": {"deliveredBy": "MERCHANT", "pickupCode": "0012"}},
        {"delivery": {"deliveredBy": "IFOOD", "pickupCode": 12}},
        {
            "delivery": {
                "deliveredBy": "IFOOD",
                "pickupCode": "\uff10\uff10\uff11\uff12",
            }
        },
        {"delivery": {"deliveredBy": "IFOOD"}},
        {"delivery": None},
    ],
)
def test_coleta_pos_recusa_detalhes_invalidos_ou_de_outra_loja(operacoes, dados):
    from pedidos.ifood_sob_demanda import EntregaIfoodIndisponivel

    cliente, pedido, _, respostas = operacoes
    respostas.append({**_detalhes_pos(cliente, pedido), **dados})
    with pytest.raises(EntregaIfoodIndisponivel):
        cliente.validar_coleta(pedido, "0012")


def _pedido_plataforma(cliente, pedido):
    return {
        "id": str(pedido),
        "merchant": {"id": str(cliente.loja)},
        "isTest": True,
        "salesChannel": "IFOOD",
        "orderType": "DELIVERY",
        "orderTiming": "IMMEDIATE",
        "delivery": {"deliveredBy": "MERCHANT"},
    }


def test_pedido_da_plataforma_usa_cotacao_por_pedido_para_pedir_entregador(operacoes):
    cliente, pedido, reqs, respostas = operacoes
    cotacao = "85f0f0d1-423b-4757-a527-c5801fba8b08"
    detalhes = _pedido_plataforma(cliente, pedido)
    respostas.extend(
        [
            detalhes,
            {
                "id": cotacao,
                "quote": {"netValue": "9.99"},
                "distance": 550,
                "expirationAt": "2099-01-01T12:00:00Z",
                "deliveryTime": {"max": 1500},
            },
            detalhes,
            None,
        ]
    )
    oferta = cliente.cotar_pedido_teste(pedido)
    assert oferta.valor == Decimal("9.99")
    assert reqs[-1].full_url.endswith(
        f"/shipping/v1.0/orders/{pedido}/deliveryAvailabilities"
    )
    cliente.solicitar_entregador_teste(pedido, oferta)
    assert reqs[-1].full_url.endswith(f"/shipping/v1.0/orders/{pedido}/requestDriver")
    assert reqs[-1].get_method() == "POST"
    assert json.loads(reqs[-1].data) == {"quoteId": cotacao}
    assert reqs[-1].get_header("Idempotency-key")
    assert sum(req.get_method() == "POST" for req in reqs[1:]) == 1


@pytest.mark.parametrize(
    "mudanca",
    [
        {"isTest": False},
        {"isTest": "true"},
        {"id": "outro"},
        {"salesChannel": "POS"},
        {"delivery": {"deliveredBy": "IFOOD"}},
        {"merchant": {"id": "outra"}},
        {"orderType": "TAKEOUT"},
    ],
)
def test_pedido_da_plataforma_bloqueia_pedido_fora_do_ensaio(operacoes, mudanca):
    from pedidos.ifood_sob_demanda import EntregaIfoodIndisponivel

    cliente, pedido, reqs, respostas = operacoes
    respostas.append({**_pedido_plataforma(cliente, pedido), **mudanca})
    with pytest.raises(EntregaIfoodIndisponivel):
        cliente.cotar_pedido_teste(pedido)
    assert len(reqs) == 2
    assert reqs[-1].get_method() == "GET"


@pytest.mark.parametrize("status", [401, 503])
def test_eventos_recuperam_sem_disparar_nova_entrega(operacoes, status):
    cliente, _, enviados, respostas = operacoes
    respostas.extend(
        [HTTPError("teste", status, "temporario", {}, io.BytesIO()), [{"id": "um"}]]
    )
    assert cliente.consultar_eventos() == [{"id": "um"}]
    assert len([r for r in enviados if r.get_method() == "GET"]) == 2
    assert all(
        r.get_method() == "GET" or r.full_url.endswith("/oauth/token") for r in enviados
    )
    assert len([r for r in enviados if r.full_url.endswith("/oauth/token")]) == (
        2 if status == 401 else 1
    )


def test_eventos_recuperam_falha_temporaria_na_autenticacao(operacoes, monkeypatch):
    from pedidos import ifood_sob_demanda

    cliente, _, _, _ = operacoes
    respostas = iter([TimeoutError(), {"accessToken": "teste", "expiresIn": 3600}, []])

    def enviar(requisicao):
        dado = next(respostas)
        if isinstance(dado, Exception):
            raise dado
        return dado

    monkeypatch.setattr(ifood_sob_demanda, "_enviar", enviar)
    assert cliente.consultar_eventos() == []
