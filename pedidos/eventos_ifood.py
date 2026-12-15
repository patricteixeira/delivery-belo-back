import logging
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from .ifood_sob_demanda import EntregaIfoodIndisponivel
from .models import EntregaIfood, EstadoEntregaIfood, EventoEntregaIfood, Pedido
from .servicos_ifood import ESTADOS_EVENTOS_IFOOD, _aplicar_estado_da_entrega

registro = logging.getLogger(__name__)
CAMPOS_DESTINO = {
    "streetName": "logradouro",
    "streetNumber": "numero",
    "city": "cidade",
    "neighborhood": "bairro",
    "postalCode": "cep",
    "complement": "complemento",
    "reference": "referencia",
}


def _destino(metadados):
    dados = metadados.get("address") if isinstance(metadados, dict) else None
    if not isinstance(dados, dict) or dados.get("country", "BR") not in ("BR", "BRA"):
        return {}
    return {
        campo: dados[chave].strip()
        for chave, campo in CAMPOS_DESTINO.items()
        if isinstance(dados.get(chave), str)
        and dados[chave].isprintable()
        and len(dados[chave]) <= 200
    }


def _limpar_operacao(entrega):
    entrega.operacao_pendente = ""
    entrega.operacao_id = None
    entrega.ocorrencia = ""


def _endereco(entrega, pedido, evento, tipo, instante, identificador):
    if entrega.ultima_mudanca_em and instante < entrega.ultima_mudanca_em:
        return
    entrega.ultima_mudanca_em = instante
    if entrega.operacao_pendente in ("aceitar_endereco", "recusar_endereco"):
        _limpar_operacao(entrega)
    destino = _destino(evento.get("metadata"))
    if tipo == "DELIVERY_ADDRESS_CHANGE_REQUESTED":
        entrega.destino_proposto = destino
        entrega.mudanca_id = identificador
        entrega.mudanca_vence_em = instante + timedelta(minutes=15)
        return
    if tipo == "DELIVERY_ADDRESS_CHANGE_ACCEPTED":
        novo = destino or entrega.destino_proposto
        if all(novo.get(campo) for campo in ("logradouro", "numero", "cidade")):
            pedido.endereco = novo
            pedido.save(update_fields=["endereco", "atualizado_em"])
            entrega.ocorrencia = "O iFood confirmou o novo endereço. Confira a comanda."
        else:
            entrega.ocorrencia = (
                "Endereço alterado no iFood. Confira o destino antes da coleta."
            )
    entrega.mudanca_id = None
    entrega.mudanca_vence_em = None
    entrega.destino_proposto = {}


def _atualizar(entrega, pedido, evento, registro_evento, coleta):
    tipo = registro_evento.tipo
    if tipo in ESTADOS_EVENTOS_IFOOD:
        _aplicar_estado_da_entrega(entrega, ESTADOS_EVENTOS_IFOOD[tipo])
        return
    if entrega.estado not in (
        EstadoEntregaIfood.SOLICITADA,
        EstadoEntregaIfood.EM_TRANSITO,
    ):
        return
    cancelamentos = ("CANCELLATION_REQUESTED", "CANCELLATION_REQUEST_FAILED")
    if (
        tipo in cancelamentos
        and EventoEntregaIfood.objects.filter(
            entrega=entrega,
            tipo__in=cancelamentos,
            ocorrido_em__gt=registro_evento.ocorrido_em,
        ).exists()
    ):
        return
    if tipo in {
        "DELIVERY_ADDRESS_CHANGE_REQUESTED",
        "DELIVERY_ADDRESS_CHANGE_ACCEPTED",
        "DELIVERY_ADDRESS_CHANGE_DENIED",
    }:
        _endereco(
            entrega,
            pedido,
            evento,
            tipo,
            registro_evento.ocorrido_em,
            registro_evento.pk,
        )
    elif tipo == "CANCELLATION_REQUESTED":
        entrega.operacao_pendente = "cancelar"
    elif (
        tipo == "CANCELLATION_REQUEST_FAILED"
        and entrega.operacao_pendente == "cancelar"
    ):
        _limpar_operacao(entrega)
        entrega.ocorrencia = "O iFood recusou o cancelamento. Confira a corrida."
    elif tipo == "ASSIGN_DRIVER" and entrega.estado == EstadoEntregaIfood.SOLICITADA:
        entrega.coleta = coleta
        if entrega.operacao_pendente == "validar_coleta":
            _limpar_operacao(entrega)
    else:
        return
    entrega.save()


def _atribuicao_atual(entrega, instante):
    return entrega.estado == EstadoEntregaIfood.SOLICITADA and not (
        EventoEntregaIfood.objects.filter(
            entrega=entrega, tipo="ASSIGN_DRIVER", ocorrido_em__gt=instante
        ).exists()
    )


def registrar_evento(cliente, entrega, evento, identificador):
    tipo = evento.get("fullCode")
    if not isinstance(tipo, str) or not tipo or len(tipo) > 100:
        return False
    try:
        instante = datetime.fromisoformat(evento["createdAt"])
    except (KeyError, TypeError, ValueError):
        return False
    if timezone.is_naive(instante):
        return False
    if EventoEntregaIfood.objects.filter(pk=identificador, entrega=entrega).exists():
        return True
    coleta = None
    if tipo == "ASSIGN_DRIVER" and _atribuicao_atual(entrega, instante):
        try:
            coleta = (
                "pendente"
                if cliente.exige_codigo_coleta(entrega.identificador)
                else "dispensada"
            )
        except EntregaIfoodIndisponivel:
            registro.warning("Coleta iFood sem validação pedido=%s", entrega.pedido_id)
            EntregaIfood.objects.filter(pk=entrega.pk, estado="solicitada").update(
                coleta="indisponivel"
            )
            return False
    with transaction.atomic():
        pedido = (
            Pedido.objetos.por_unidade(entrega.pedido.unidade_id)
            .select_for_update()
            .get(pk=entrega.pedido_id)
        )
        atual = EntregaIfood.objects.select_for_update().get(pk=entrega.pk)
        recebido, novo = EventoEntregaIfood.objects.get_or_create(
            pk=identificador,
            defaults={"entrega": atual, "tipo": tipo, "ocorrido_em": instante},
        )
        if novo:
            if tipo != "ASSIGN_DRIVER" or (
                coleta and _atribuicao_atual(atual, instante)
            ):
                _atualizar(atual, pedido, evento, recebido, coleta)
            registro.info(
                "Evento iFood pedido=%s evento=%s tipo=%s",
                pedido.id,
                identificador,
                tipo,
            )
        return recebido.entrega_id == entrega.pk
