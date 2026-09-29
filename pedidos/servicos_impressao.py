"""Fila durável da primeira comanda; o navegador não comprova saída física."""

from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import ComandaImpressao, EstacaoImpressao, EstadoPedido, EventoPedido
from .servicos import consultar_pedido_historico

PRAZO_RESERVA = timedelta(minutes=2)


class ImpressaoIndisponivel(ValueError):
    pass


def enfileirar_comanda(pedido):
    if pedido.unidade.impressao_automatica:
        ComandaImpressao.objetos.por_unidade(pedido.unidade_id).get_or_create(
            pedido=pedido, defaults={"unidade_id": pedido.unidade_id}
        )


def _ocupar_estacao(unidade, identificador):
    agora = timezone.now()
    EstacaoImpressao.objetos.por_unidade(unidade).get_or_create(
        unidade=unidade, defaults={"identificador": identificador, "vence_em": agora}
    )
    estacao = (
        EstacaoImpressao.objetos.por_unidade(unidade)
        .select_for_update()
        .get(unidade=unidade)
    )
    if estacao.identificador != identificador and estacao.vence_em > agora:
        raise ImpressaoIndisponivel(
            "Outra estação da cozinha está recebendo as comandas."
        )
    estacao.identificador = identificador
    estacao.vence_em = agora + PRAZO_RESERVA
    estacao.save(update_fields=["identificador", "vence_em", "atualizado_em"])


@transaction.atomic
def reservar_comanda(*, unidade, estacao):
    unidade.refresh_from_db(fields=["impressao_automatica"])
    if not unidade.impressao_automatica:
        return None
    _ocupar_estacao(unidade, estacao)
    agora = timezone.now()
    comanda = (
        ComandaImpressao.objetos.por_unidade(unidade)
        .select_for_update(of=("self",))
        .filter(enviada_em__isnull=True, pedido__estado=EstadoPedido.EM_PREPARO)
        .filter(
            Q(reserva__isnull=True) | Q(reservada_ate__lte=agora) | Q(estacao=estacao)
        )
        .order_by("criado_em", "id")
        .first()
    )
    if comanda is None:
        return None
    if (
        comanda.estacao != estacao
        or not comanda.reserva
        or comanda.reservada_ate <= agora
    ):
        comanda.reserva = uuid4()
        comanda.estacao = estacao
    comanda.reservada_ate = agora + PRAZO_RESERVA
    comanda.save(update_fields=["reserva", "estacao", "reservada_ate", "atualizado_em"])
    return comanda, consultar_pedido_historico(
        unidade=unidade, pedido_id=comanda.pedido_id
    )


@transaction.atomic
def autorizar_envio_comanda(*, unidade, comanda_id, estacao, reserva, ator):
    unidade.refresh_from_db(fields=["impressao_automatica"])
    _ocupar_estacao(unidade, estacao)
    comanda = (
        ComandaImpressao.objetos.por_unidade(unidade)
        .select_for_update(of=("self",))
        .select_related("pedido")
        .filter(
            pk=comanda_id,
            estacao=estacao,
            reserva=reserva,
            reservada_ate__gt=timezone.now(),
            enviada_em__isnull=True,
            pedido__estado=EstadoPedido.EM_PREPARO,
        )
        .first()
    )
    if not unidade.impressao_automatica or comanda is None:
        raise ImpressaoIndisponivel(
            "Esta comanda já foi solicitada ou a reserva não está mais disponível. "
            "Confira a impressora antes de reimprimir."
        )
    comanda.enviada_em = timezone.now()
    comanda.save(update_fields=["enviada_em", "atualizado_em"])
    EventoPedido.objects.create(
        pedido=comanda.pedido,
        ator=ator,
        tipo="impressao_solicitada",
        de_estado=comanda.pedido.estado,
        para_estado=comanda.pedido.estado,
    )
