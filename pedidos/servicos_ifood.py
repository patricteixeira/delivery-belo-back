import json
import re
from datetime import timedelta
from decimal import Decimal
from functools import lru_cache
from uuid import NAMESPACE_URL, UUID, uuid5

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from mensagens.agendamento import agendar_aviso_estado
from pagamentos.models import EstadoPagamento, Pagamento

from .geocodificacao_entrega import coordenadas_de_entrega
from .ifood_sob_demanda import (
    EntregaIfoodIndisponivel,
    SobDemandaIfood,
    SolicitacaoIfoodSemConfirmacao,
)
from .models import EntregaIfood, EstadoEntregaIfood, EstadoPedido, Pedido, TipoEntrega
from .rotas_entrega import ServicoDeRotasIndisponivel, TrajetoNaoEncontrado

ESTADOS_PARA_DESPACHO = (EstadoPedido.EM_PREPARO, EstadoPedido.PRONTO)
PRAZO_PARA_DESPACHO = timedelta(minutes=10)
PRAZO_ENVIO_INCERTO = timedelta(minutes=2)
ORIENTACAO_ENVIO_INCERTO = (
    "Confira no iFood se a corrida foi registrada antes de reenviar."
)


def _unidade_ifood():
    if all(
        (
            settings.IFOOD_LOJA_ID,
            settings.IFOOD_APLICATIVO_ID,
            settings.IFOOD_APLICATIVO_SEGREDO,
            settings.AMAZON_LOCATION_CHAVE,
        )
    ):
        return settings.IFOOD_ENTREGA_AUTOMATICA_UNIDADE
    return ""


def _cliente_ifood():
    return _conexao(
        UUID(settings.IFOOD_LOJA_ID),
        settings.IFOOD_APLICATIVO_ID,
        settings.IFOOD_APLICATIVO_SEGREDO,
    )


@lru_cache(maxsize=1)
def _conexao(loja, aplicativo, segredo):
    return SobDemandaIfood(loja, aplicativo, segredo)


def distancia_para_frete(unidade, endereco):
    if unidade.slug != _unidade_ifood():
        return None
    # Reutiliza apenas a distância no checkout. O despacho exige uma nova cotação.
    campos = [endereco[campo] for campo in ("cidade", "cep", "logradouro", "numero")]
    assinatura = salted_hmac(
        "distancia-ifood",
        json.dumps([settings.IFOOD_LOJA_ID, unidade.slug, campos]),
        algorithm="sha256",
    ).hexdigest()
    chave = f"ifood:distancia:{assinatura}"
    metros = cache.get(chave)
    if metros is None:
        try:
            latitude, longitude, _ = coordenadas_de_entrega(endereco)
            cotacao = _cliente_ifood().cotar(latitude=latitude, longitude=longitude)
        except ValueError as erro:
            raise TrajetoNaoEncontrado(str(erro)) from erro
        except EntregaIfoodIndisponivel as erro:
            raise ServicoDeRotasIndisponivel(str(erro)) from erro
        metros = cotacao.distancia_metros
        if type(metros) is not int or metros <= 0:
            raise ServicoDeRotasIndisponivel("O iFood não confirmou a distância.")
        cache.set(chave, metros, timeout=60)
    return metros


def agendar_entrega_ifood(pedido):
    if (
        pedido.tipo_entrega == TipoEntrega.ENTREGA
        and pedido.aceito_em
        and pedido.unidade.slug == _unidade_ifood()
    ):
        EntregaIfood.objects.get_or_create(pedido=pedido)


def _item_ifood(item):
    unitario = item.preco_unitario_snapshot
    adicionais = sum(
        (adicional.acrescimo_preco_snapshot for adicional in item.adicionais.all()),
        Decimal("0.00"),
    )
    valor = unitario * item.quantidade
    valor_adicionais = adicionais * item.quantidade
    return {
        "id": str(uuid5(NAMESPACE_URL, f"belo-delivery/item/{item.id}")),
        "name": item.nome_snapshot[:50],
        "quantity": item.quantidade,
        "unitPrice": float(unitario),
        "price": float(valor),
        "optionsPrice": float(valor_adicionais),
        "totalPrice": float(valor + valor_adicionais),
    }


def _montar_pedido_ifood(pedido, cotacao, latitude, longitude, uf):
    endereco = pedido.endereco
    telefone = re.sub(r"\D", "", pedido.cliente_telefone)
    if len(telefone) in (10, 11):
        telefone = "55" + telefone
    if not telefone.startswith("55") or len(telefone) not in (12, 13):
        raise ValueError("O telefone do pedido é inválido para entrega pelo iFood.")

    itens = [
        _item_ifood(item) for item in pedido.itens.prefetch_related("adicionais").all()
    ]
    if not itens:
        raise ValueError("O pedido não possui itens para enviar ao iFood.")

    return {
        "customer": {
            "name": pedido.cliente_nome[:50],
            "phone": {
                "type": "CUSTOMER",
                "countryCode": "55",
                "areaCode": telefone[2:4],
                "number": telefone[4:],
            },
        },
        "delivery": {
            "merchantFee": float(pedido.taxa_entrega),
            "preparationTime": pedido.unidade.tempo_estimado_retirada_min * 60,
            "quoteId": str(cotacao.identificador),
            "deliveryAddress": {
                "postalCode": endereco["cep"].replace("-", ""),
                "streetNumber": endereco["numero"],
                "streetName": endereco["logradouro"],
                "neighborhood": endereco["bairro"],
                "city": endereco["cidade"],
                "state": uf,
                "country": "BR",
                "complement": endereco.get("complemento", "")[:50],
                "reference": endereco.get("referencia", "")[:70],
                "coordinates": {"latitude": latitude, "longitude": longitude},
            },
        },
        "items": itens,
    }


def _atualizar_entrega(entrega_id, estado_anterior, estado, **campos):
    return EntregaIfood.objects.filter(pk=entrega_id, estado=estado_anterior).update(
        estado=estado, atualizado_em=timezone.now(), **campos
    )


def _pedido_apto_para_envio(pedido):
    return (
        pedido.tipo_entrega == TipoEntrega.ENTREGA
        and pedido.aceito_em is not None
        and pedido.estado in ESTADOS_PARA_DESPACHO
        and Pagamento.objetos.por_unidade(pedido.unidade_id)
        .filter(pedido_id=pedido.id, estado=EstadoPagamento.APROVADO)
        .exists()
    )


def _recusar_envio(entrega):
    _atualizar_entrega(
        entrega.id,
        EstadoEntregaIfood.PENDENTE,
        EstadoEntregaIfood.FALHOU,
        ocorrencia="O pedido mudou ou deixou de estar apto a receber a entrega.",
    )


@transaction.atomic
def _reservar_envio(entrega, cotacao):
    pedido = (
        Pedido.objetos.por_unidade(entrega.pedido.unidade_id)
        .select_for_update()
        .get(pk=entrega.pedido_id)
    )
    if (
        not _pedido_apto_para_envio(pedido)
        or pedido.endereco != entrega.pedido.endereco
        or pedido.cliente_nome != entrega.pedido.cliente_nome
        or pedido.cliente_telefone != entrega.pedido.cliente_telefone
    ):
        _recusar_envio(entrega)
        return False

    return bool(
        _atualizar_entrega(
            entrega.id,
            EstadoEntregaIfood.PENDENTE,
            EstadoEntregaIfood.ENVIANDO,
            valor_cotado=cotacao.valor,
        )
    )


def _processar_entrega(entrega, cliente):
    pedido = entrega.pedido
    if not _pedido_apto_para_envio(pedido):
        _recusar_envio(entrega)
        return
    try:
        latitude, longitude, uf = coordenadas_de_entrega(pedido.endereco)
        cotacao = cliente.cotar(latitude=latitude, longitude=longitude)
        if cotacao.expira_em <= timezone.now():
            return
        corpo = _montar_pedido_ifood(pedido, cotacao, latitude, longitude, uf)
    except EntregaIfoodIndisponivel:
        # Consulta pode ser repetida. O prazo da fila limita essas tentativas.
        return
    except (KeyError, ValueError):
        _atualizar_entrega(
            entrega.id,
            EstadoEntregaIfood.PENDENTE,
            EstadoEntregaIfood.FALHOU,
            ocorrencia="Confira o endereço, o telefone e os itens do pedido.",
        )
        return
    if not _reservar_envio(entrega, cotacao):
        return

    try:
        resultado = cliente.solicitar_entrega(corpo)
    except SolicitacaoIfoodSemConfirmacao:
        _atualizar_entrega(
            entrega.id,
            EstadoEntregaIfood.ENVIANDO,
            EstadoEntregaIfood.INCERTO,
            ocorrencia=ORIENTACAO_ENVIO_INCERTO,
        )
    except EntregaIfoodIndisponivel:
        _atualizar_entrega(
            entrega.id,
            EstadoEntregaIfood.ENVIANDO,
            EstadoEntregaIfood.FALHOU,
            ocorrencia="O iFood recusou a solicitação. Confira a entrega no painel.",
        )
    else:
        _atualizar_entrega(
            entrega.id,
            EstadoEntregaIfood.ENVIANDO,
            EstadoEntregaIfood.SOLICITADA,
            identificador=resultado.identificador,
            link_rastreio=resultado.link_rastreio,
        )


def processar_entregas_ifood():
    unidade = _unidade_ifood()
    if not unidade:
        return
    momento = timezone.now()
    entregas = EntregaIfood.objects.filter(pedido__unidade__slug=unidade)
    entregas.filter(
        estado=EstadoEntregaIfood.ENVIANDO,
        atualizado_em__lt=momento - PRAZO_ENVIO_INCERTO,
    ).update(
        estado=EstadoEntregaIfood.INCERTO,
        ocorrencia=ORIENTACAO_ENVIO_INCERTO,
        atualizado_em=momento,
    )
    pendentes = entregas.filter(estado=EstadoEntregaIfood.PENDENTE)
    pendentes.filter(criado_em__lt=momento - PRAZO_PARA_DESPACHO).update(
        estado=EstadoEntregaIfood.FALHOU,
        ocorrencia="Não foi possível solicitar a corrida no prazo de preparo.",
        atualizado_em=momento,
    )
    # A espera pelas outras cotações pode deixar os dados do pedido desatualizados.
    fila = list(pendentes.order_by("criado_em").values_list("pk", flat=True)[:10])
    if fila:
        cliente = _cliente_ifood()
        for entrega_id in fila:
            entrega = (
                pendentes.select_related("pedido", "pedido__unidade")
                .filter(pk=entrega_id)
                .first()
            )
            if entrega is not None:
                _processar_entrega(entrega, cliente)


ESTADOS_EVENTOS_IFOOD = {
    "CANCELLED": EstadoEntregaIfood.CANCELADA,
    "CONCLUDED": EstadoEntregaIfood.CONCLUIDA,
    "COLLECTED": EstadoEntregaIfood.EM_TRANSITO,
    "DISPATCHED": EstadoEntregaIfood.EM_TRANSITO,
    "DELIVERY_IN_TRANSIT": EstadoEntregaIfood.EM_TRANSITO,
    "DELIVERY_CONCLUDED": EstadoEntregaIfood.CONCLUIDA,
    "DELIVERY_CANCELLED": EstadoEntregaIfood.CANCELADA,
}
ESTADOS_PEDIDO_POR_ENTREGA = {
    EstadoEntregaIfood.EM_TRANSITO: EstadoPedido.SAIU_PARA_ENTREGA,
    EstadoEntregaIfood.CONCLUIDA: EstadoPedido.CONCLUIDO,
}


@transaction.atomic
def _aplicar_estado_da_entrega(entrega, estado):
    from .servicos import _alterar_estado_e_registrar_evento

    pedido = (
        Pedido.objetos.por_unidade(entrega.pedido.unidade_id)
        .select_for_update()
        .get(pk=entrega.pedido_id)
    )
    atual = EntregaIfood.objects.select_for_update().get(pk=entrega.id)
    if atual.estado == estado or atual.estado not in (
        EstadoEntregaIfood.SOLICITADA,
        EstadoEntregaIfood.EM_TRANSITO,
    ):
        return

    atual.estado = estado
    if estado == EstadoEntregaIfood.EM_TRANSITO:
        if atual.operacao_pendente == "validar_coleta":
            atual.operacao_pendente = ""
            atual.operacao_id = None
        if atual.coleta in ("pendente", "indisponivel"):
            atual.ocorrencia = (
                "Saída informada pelo iFood sem validação local do código. "
                "Confira a coleta."
            )
    else:
        atual.link_rastreio = ""
        atual.mudanca_id = None
        atual.mudanca_vence_em = None
        atual.destino_proposto = {}
        atual.operacao_pendente = ""
        atual.operacao_id = None
        atual.ocorrencia = ""
    if estado == EstadoEntregaIfood.CANCELADA:
        atual.ocorrencia = "O iFood cancelou a corrida. Verifique a entrega no painel."
    atual.save()

    novo_estado = ESTADOS_PEDIDO_POR_ENTREGA.get(estado)
    if (
        novo_estado
        and pedido.estado != novo_estado
        and pedido.estado
        in (
            *ESTADOS_PARA_DESPACHO,
            EstadoPedido.SAIU_PARA_ENTREGA,
        )
    ):
        evento = _alterar_estado_e_registrar_evento(
            pedido=pedido,
            para_estado=novo_estado,
            ator=None,
            tipo_evento=f"entrega_ifood_{estado}",
        )
        if pedido.contato_whatsapp_id:
            transaction.on_commit(
                lambda: agendar_aviso_estado(
                    pedido.id, evento.id, aguardar_desfazer=False
                ),
                robust=True,
            )


def sincronizar_entregas_ifood():
    from .eventos_ifood import registrar_evento

    unidade = _unidade_ifood()
    if not unidade:
        return
    consulta = EntregaIfood.objects.filter(pedido__unidade__slug=unidade)
    cliente = _cliente_ifood()
    confirmados = set()
    eventos = [item for item in cliente.consultar_eventos() if isinstance(item, dict)]
    for evento in sorted(eventos, key=lambda item: str(item.get("createdAt", ""))):
        if evento.get("merchantId") != settings.IFOOD_LOJA_ID:
            continue
        try:
            identificador = UUID(str(evento.get("id")))
            pedido_externo = UUID(str(evento.get("orderId")))
        except ValueError:
            continue
        if identificador in confirmados:
            continue
        entrega = (
            consulta.select_related("pedido")
            .filter(identificador=pedido_externo)
            .first()
        )
        if entrega and registrar_evento(cliente, entrega, evento, identificador):
            cliente.confirmar_eventos([str(identificador)])
            confirmados.add(identificador)
