from datetime import timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from django.test import Client
from django.utils import timezone

from pedidos import servicos_ifood
from pedidos.ifood_sob_demanda import SolicitacaoIfoodSemConfirmacao
from pedidos.models import EntregaIfood, EstadoPedido, TipoEntrega
from pedidos.serializadores import PedidoAdministrativoSerializer
from tests.test_api_pedidos_administrativos import (
    _cliente_autenticado,
    _criar_operador,
    _criar_pedido,
    _obter_token_csrf,
    _rota_estado,
    _rota_fila,
)
from unidades.models import Unidade

pytestmark = pytest.mark.django_db


@pytest.fixture
def corrida(settings, monkeypatch):
    settings.IFOOD_ENTREGA_AUTOMATICA_UNIDADE = "bh"
    settings.IFOOD_LOJA_ID = str(uuid4())
    settings.IFOOD_APLICATIVO_ID = "teste"
    settings.IFOOD_APLICATIVO_SEGREDO = "teste"
    settings.AMAZON_LOCATION_CHAVE = "teste"
    unidade = Unidade.objects.create(nome="Belô", slug="bh")
    pedido = _criar_pedido(
        unidade, EstadoPedido.PRONTO, tipo_entrega=TipoEntrega.ENTREGA
    )
    entrega = EntregaIfood.objects.create(
        pedido=pedido, estado="solicitada", identificador=uuid4()
    )
    api = Mock()
    api.motivos_cancelamento.return_value = [
        {"codigo": 817, "descricao": "Cliente solicitou"}
    ]
    monkeypatch.setattr(servicos_ifood, "_cliente_ifood", lambda: api)
    cliente = _cliente_autenticado(_criar_operador(unidade, papel="gerente_unidade"))
    rota = f"{_rota_fila(unidade)}{pedido.id}/entrega-ifood/"

    def agir(acao, **dados):
        return cliente.post(
            rota,
            {"acao": acao, **dados},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=_obter_token_csrf(cliente),
        )

    def evento(nome, *, meta=None, atraso=0, chave=None):
        identificador = chave or str(uuid4())
        api.consultar_eventos.return_value = [
            {
                "id": identificador,
                "merchantId": settings.IFOOD_LOJA_ID,
                "orderId": str(entrega.identificador),
                "fullCode": nome,
                "createdAt": (timezone.now() - timedelta(minutes=atraso)).isoformat(),
                "metadata": meta or {},
            }
        ]
        servicos_ifood.sincronizar_entregas_ifood()
        entrega.refresh_from_db()
        pedido.refresh_from_db()
        return identificador

    return cliente, rota, agir, evento, pedido, entrega, api


def test_cancelamento_separado_do_pagamento_apenas_depois_do_evento(corrida):
    cliente, rota, agir, evento, pedido, entrega, api = corrida
    assert cliente.get(rota).json()["motivos"] == api.motivos_cancelamento.return_value
    assert agir("cancelar", motivo=999).status_code == 400
    api.cancelar.assert_not_called()
    assert agir("cancelar", motivo=817).status_code == 202
    assert agir("cancelar", motivo=817).status_code == 409
    api.cancelar.assert_called_once()
    entrega.refresh_from_db()
    assert entrega.estado == "solicitada"
    evento("CANCELLATION_REQUEST_FAILED")
    assert "recus" in entrega.ocorrencia.lower()
    assert agir("cancelar", motivo=817).status_code == 202
    evento("CANCELLED")
    assert entrega.estado == "cancelada"
    assert pedido.estado == EstadoPedido.PRONTO
    assert agir("cancelar", motivo=817).status_code == 409


def test_resposta_perdida_bloqueia_reenvio_e_aguarda_ifood(corrida):
    _, _, agir, evento, _, entrega, api = corrida
    api.cancelar.side_effect = SolicitacaoIfoodSemConfirmacao()
    assert agir("cancelar", motivo=817).status_code == 202
    assert agir("cancelar", motivo=817).status_code == 409
    api.cancelar.assert_called_once()
    evento("DELIVERY_CANCELLED")
    assert entrega.estado == "cancelada"


def test_permissoes_csrf_e_isolamento(corrida):
    cliente, rota, _, _, pedido, _, api = corrida
    assert Client().get(rota).status_code == 401
    assert cliente.post(rota, {}).status_code == 403
    outro = Unidade.objects.create(nome="Outra", slug="sp")
    estranho = _cliente_autenticado(_criar_operador(outro, papel="gerente_unidade"))
    assert estranho.get(rota).status_code == 403
    comum = _cliente_autenticado(_criar_operador(pedido.unidade))
    assert comum.get(rota).status_code == 403
    assert (
        comum.post(
            rota,
            {"acao": "cancelar", "motivo": 817},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=_obter_token_csrf(comum),
        ).status_code
        == 403
    )
    api.cancelar.assert_not_called()
    api.motivos_cancelamento.assert_not_called()


DESTINO = {
    "address": {
        "city": "Belo Horizonte",
        "streetName": "Rua Nova",
        "streetNumber": "20",
        "neighborhood": "Centro",
        "state": "MG",
        "country": "BR",
        "complement": "Sala 1",
    }
}


def test_destino_proposto_fica_restrito_a_gerencia_e_ao_prazo(corrida):
    gerente, _, _, evento, pedido, entrega, _ = corrida
    atendente = _cliente_autenticado(_criar_operador(pedido.unidade))
    evento("DELIVERY_ADDRESS_CHANGE_REQUESTED", meta=DESTINO)
    rota = _rota_fila(pedido.unidade)
    assert "Rua Nova" in gerente.get(rota).content.decode()
    resposta = atendente.get(rota)
    assert resposta.status_code == 200
    assert resposta.json()["pedidos"][0]["entrega_ifood"]["mudanca"] is None
    assert "Rua Nova" not in resposta.content.decode()
    assert (
        PedidoAdministrativoSerializer(pedido).data["entrega_ifood"]["mudanca"] is None
    )
    entrega.mudanca_vence_em = timezone.now() - timedelta(seconds=1)
    entrega.save()
    assert "Rua Nova" not in gerente.get(rota).content.decode()


def test_mudanca_exige_pedido_atual_e_confirmacao_externa(corrida):
    gerente, _, agir, evento, pedido, entrega, api = corrida
    anterior = pedido.endereco.copy()
    chave = evento("DELIVERY_ADDRESS_CHANGE_REQUESTED", meta=DESTINO)
    info = gerente.get(_rota_fila(pedido.unidade)).json()["pedidos"][0]["entrega_ifood"]
    assert info["mudanca"]["endereco"]["logradouro"] == "Rua Nova"
    assert agir("aceitar_endereco", evento=str(uuid4())).status_code == 409
    assert agir("aceitar_endereco", evento=chave).status_code == 202
    api.responder_endereco.assert_called_once()
    evento("DELIVERY_ADDRESS_CHANGE_REQUESTED", meta=DESTINO, chave=chave)
    assert agir("recusar_endereco", evento=chave).status_code == 409
    assert pedido.endereco == anterior
    evento("DELIVERY_ADDRESS_CHANGE_ACCEPTED")
    assert pedido.endereco["logradouro"] == "Rua Nova"
    assert pedido.endereco["numero"] == "20"
    assert not pedido.endereco.get("cep")
    assert entrega.mudanca_id is None
    evento("DELIVERY_ADDRESS_CHANGE_REQUESTED", meta=DESTINO, chave=chave)
    assert entrega.mudanca_id is None


def test_prazo_e_recusa_preservam_endereco(corrida):
    _, _, agir, evento, pedido, _, api = corrida
    anterior = pedido.endereco
    chave = evento("DELIVERY_ADDRESS_CHANGE_REQUESTED", meta=DESTINO, atraso=16)
    assert agir("aceitar_endereco", evento=chave).status_code == 409
    chave = evento("DELIVERY_ADDRESS_CHANGE_REQUESTED", meta=DESTINO)
    assert agir("recusar_endereco", evento=chave).status_code == 202
    assert api.responder_endereco.call_args.args[1] is False
    evento("DELIVERY_ADDRESS_CHANGE_DENIED")
    assert pedido.endereco == anterior


def test_codigo_de_coleta_nao_substitui_evento_de_saida(corrida):
    cliente, _, agir, evento, pedido, entrega, api = corrida
    api.exige_codigo_coleta.return_value = True
    api.validar_coleta.side_effect = [False, True]
    evento("ASSIGN_DRIVER")
    assert entrega.coleta == "pendente"
    assert (
        cliente.patch(
            _rota_estado(pedido.unidade, pedido),
            {"estado": "saiu_para_entrega"},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=_obter_token_csrf(cliente),
        ).status_code
        == 409
    )
    assert agir("validar_coleta", codigo="abcd").status_code == 400
    assert agir("validar_coleta", codigo="1234").status_code == 400
    assert agir("validar_coleta", codigo="0012").status_code == 200
    assert api.validar_coleta.call_args.args[1] == "0012"
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.PRONTO
    assert "0012" not in str(list(pedido.eventos.values("detalhes")))
    evento("DELIVERY_IN_TRANSIT")
    assert pedido.estado == EstadoPedido.SAIU_PARA_ENTREGA
    assert agir("validar_coleta", codigo="0012").status_code == 409


def test_nao_confirma_eventos_de_outros_pedidos_da_loja(corrida, settings):
    *_, api = corrida
    api.consultar_eventos.return_value = [
        {
            "id": str(uuid4()),
            "orderId": str(uuid4()),
            "merchantId": settings.IFOOD_LOJA_ID,
            "fullCode": "CANCELLED",
            "createdAt": timezone.now().isoformat(),
        }
    ]
    servicos_ifood.sincronizar_entregas_ifood()
    api.confirmar_eventos.assert_not_called()


def test_saida_preserva_novo_destino_ate_confirmacao(corrida):
    _, _, agir, evento, pedido, entrega, _ = corrida
    chave = evento("DELIVERY_ADDRESS_CHANGE_REQUESTED", meta=DESTINO)
    assert agir("aceitar_endereco", evento=chave).status_code == 202
    evento("DELIVERY_IN_TRANSIT")
    assert entrega.operacao_pendente == "aceitar_endereco"
    evento("DELIVERY_ADDRESS_CHANGE_ACCEPTED")
    assert pedido.endereco["logradouro"] == "Rua Nova"


def test_saida_nao_libera_segundo_cancelamento_e_alerta_se_codigo_faltou(corrida):
    _, _, agir, evento, pedido, entrega, api = corrida
    api.exige_codigo_coleta.return_value = True
    evento("ASSIGN_DRIVER")
    assert agir("cancelar", motivo=817).status_code == 202
    evento("DELIVERY_IN_TRANSIT")
    assert pedido.estado == EstadoPedido.SAIU_PARA_ENTREGA
    assert "código" in entrega.ocorrencia
    assert agir("cancelar", motivo=817).status_code == 409
    api.cancelar.assert_called_once()


def test_atribuicao_antiga_nao_desfaz_validacao_nem_consulta_apos_conclusao(corrida):
    _, _, agir, evento, _, entrega, api = corrida
    api.exige_codigo_coleta.return_value = True
    evento("ASSIGN_DRIVER")
    assert agir("validar_coleta", codigo="0012").status_code == 200
    evento("ASSIGN_DRIVER", atraso=3)
    assert entrega.coleta == "conferida"
    evento("DELIVERY_CONCLUDED")
    evento("ASSIGN_DRIVER")
    api.exige_codigo_coleta.assert_called_once()


def test_eventos_independem_da_tarefa_que_chama_entregadores(settings):
    nomes = {
        regra["task"]: regra["schedule"]
        for regra in settings.CELERY_BEAT_SCHEDULE.values()
    }
    assert nomes["pedidos.tarefas.solicitar_entregas_ifood"] == 30
    assert nomes["pedidos.tarefas.consultar_eventos_ifood"] == 30


def test_alerta_apos_tres_falhas_seguidas_do_polling(corrida, caplog):
    from pedidos.ifood_sob_demanda import EntregaIfoodIndisponivel
    from pedidos.tarefas import consultar_eventos_ifood

    *_, api = corrida
    api.consultar_eventos.side_effect = EntregaIfoodIndisponivel("teste")
    for _ in range(3):
        with pytest.raises(EntregaIfoodIndisponivel):
            consultar_eventos_ifood()
    assert "iFood sem sincronização" in caplog.text
    api.consultar_eventos.side_effect = None
    api.consultar_eventos.return_value = []
    consultar_eventos_ifood()
    caplog.clear()
    api.consultar_eventos.side_effect = EntregaIfoodIndisponivel("teste")
    with pytest.raises(EntregaIfoodIndisponivel):
        consultar_eventos_ifood()
    assert "iFood sem sincronização" not in caplog.text


@pytest.mark.parametrize("fim", ["DELIVERY_CANCELLED", "DELIVERY_CONCLUDED"])
def test_fim_da_entrega_remove_rastreio_e_destino_temporario(corrida, fim):
    _, _, _, evento, _, entrega, _ = corrida
    entrega.link_rastreio = f"https://meupedido.ifood.com.br/{entrega.identificador}"
    entrega.save()
    evento("DELIVERY_ADDRESS_CHANGE_REQUESTED", meta=DESTINO)
    evento(fim)
    assert not entrega.destino_proposto
    assert not entrega.link_rastreio


@pytest.mark.parametrize(
    "link", ["https://outro.invalid/pedido", "http://meupedido.ifood.com.br/teste"]
)
def test_rastreio_fora_do_dominio_oficial_nunca_chega_ao_cliente(corrida, link):
    _, _, _, _, pedido, entrega, _ = corrida
    entrega.link_rastreio = link
    entrega.save()
    resposta = Client().get(f"/api/pedidos/{pedido.codigo_publico}/")
    assert resposta.status_code == 200
    assert "link_rastreio_ifood" not in resposta.json()


@pytest.mark.parametrize("estado", [EstadoPedido.CANCELADO, EstadoPedido.CONCLUIDO])
def test_pedido_encerrado_oculta_rastreio_mesmo_sem_evento_final(corrida, estado):
    _, _, _, _, pedido, entrega, _ = corrida
    entrega.link_rastreio = f"https://meupedido.ifood.com.br/{entrega.identificador}"
    entrega.save()
    pedido.estado = estado
    pedido.save(update_fields=["estado"])
    resposta = Client().get(f"/api/pedidos/{pedido.codigo_publico}/")
    assert resposta.status_code == 200
    assert "link_rastreio_ifood" not in resposta.json()


def test_cancelamento_remove_rastreio_e_nao_expoe_detalhes_internos(corrida):
    _, _, _, evento, pedido, entrega, _ = corrida
    entrega.link_rastreio = f"https://meupedido.ifood.com.br/{entrega.identificador}"
    entrega.save()
    rota = f"/api/pedidos/{pedido.codigo_publico}/"
    evento("DELIVERY_ADDRESS_CHANGE_REQUESTED", meta=DESTINO)
    antes = Client().get(rota).json()
    assert antes["link_rastreio_ifood"] == entrega.link_rastreio
    assert "Rua Nova" not in str(antes)
    assert "entrega_ifood" not in antes
    evento("DELIVERY_CANCELLED")
    assert "link_rastreio_ifood" not in Client().get(rota).json()


def test_requisicao_atrasada_nao_reabre_cancelamento_recusado(corrida):
    _, _, agir, evento, _, entrega, _ = corrida
    assert agir("cancelar", motivo=817).status_code == 202
    evento("CANCELLATION_REQUEST_FAILED")
    evento("CANCELLATION_REQUESTED", atraso=1)
    assert not entrega.operacao_pendente
    assert "recus" in entrega.ocorrencia


def test_troca_de_entregador_durante_validacao_nao_autoriza_entrega(corrida):
    _, _, agir, evento, _, entrega, api = corrida
    api.exige_codigo_coleta.return_value = True
    evento("ASSIGN_DRIVER")

    def alterar_entregador(*args):
        evento("ASSIGN_DRIVER")
        return True

    api.validar_coleta.side_effect = alterar_entregador
    assert agir("validar_coleta", codigo="1234").status_code == 409
    entrega.refresh_from_db()
    assert entrega.coleta == "pendente"


def test_codigo_conferido_sem_confirmacao_remota_mantem_pedido_na_cozinha(corrida):
    _, _, agir, evento, pedido, entrega, api = corrida
    api.exige_codigo_coleta.return_value = True
    api.validar_coleta.return_value = True
    evento("ASSIGN_DRIVER")
    retorno = agir("validar_coleta", codigo="0012")
    assert retorno.status_code == 200
    assert "Código conferido" in retorno.json()["mensagem"]
    pedido.refresh_from_db()
    entrega.refresh_from_db()
    assert entrega.coleta == "conferida"
    assert pedido.estado == EstadoPedido.PRONTO
    assert "0012" not in str(
        PedidoAdministrativoSerializer(pedido).data["entrega_ifood"]
    )
    evento("DELIVERY_IN_TRANSIT")
    assert pedido.estado == EstadoPedido.SAIU_PARA_ENTREGA


@pytest.mark.parametrize("saida", ["COLLECTED", "DISPATCHED"])
def test_saida_real_do_sob_demanda_nao_depende_de_delivery_in_transit(corrida, saida):
    _, _, _, evento, pedido, entrega, _ = corrida
    evento(saida)
    assert entrega.estado == "em_transito"
    assert pedido.estado == EstadoPedido.SAIU_PARA_ENTREGA
    evento("DISPATCHED")
    evento("DELIVERY_IN_TRANSIT")
    assert pedido.eventos.filter(tipo="entrega_ifood_em_transito").count() == 1
    evento("CONCLUDED")
    evento("COLLECTED")
    assert entrega.estado == "concluida"
    assert pedido.estado == EstadoPedido.CONCLUIDO


def test_evento_processado_e_confirmado_antes_de_consultar_proxima_coleta(
    corrida, settings
):
    _, _, _, _, _, entrega, api = corrida
    evento = {
        "merchantId": settings.IFOOD_LOJA_ID,
        "orderId": str(entrega.identificador),
        "createdAt": timezone.now().isoformat(),
    }
    primeiro = {**evento, "id": str(uuid4()), "fullCode": "CONFIRMED"}
    segundo = {**evento, "id": str(uuid4()), "fullCode": "ASSIGN_DRIVER"}
    api.consultar_eventos.return_value = [primeiro, primeiro, segundo]
    ordem = []
    api.confirmar_eventos.side_effect = ordem.extend
    api.exige_codigo_coleta.side_effect = lambda pedido: ordem.append("consulta")
    servicos_ifood.sincronizar_entregas_ifood()
    assert ordem == [primeiro["id"], "consulta", segundo["id"]]
