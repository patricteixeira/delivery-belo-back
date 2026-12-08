"""Alterações acordadas após o pagamento, sem reescrever a compra original."""

from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum

from pagamentos.models import DevolucaoPix, EstadoPagamento, Pagamento

from .models import AjusteItemPedido, ComandaImpressao, EstadoPedido, EventoPedido
from .servicos import (
    PAPEIS_QUE_CANCELAM,
    ItemPedidoInvalido,
    ItemSolicitado,
    PedidoOperacionalNaoEncontrado,
    TransicaoPedidoInvalida,
    _alterar_estado_e_registrar_evento,
    _bloquear_pedido,
    _calcular_item,
    _validar_permissao_operacional,
)


def _dados_substituto(unidade, item, entrada):
    calculado = _calcular_item(
        unidade,
        ItemSolicitado(
            produto_id=entrada.get("produto_id"),
            quantidade=item.quantidade,
            adicionais_ids=tuple(entrada.get("adicionais_ids", [])),
            observacao=item.observacao,
        ),
    )
    original = _total_item(item)
    if calculado.total != original:
        raise ItemPedidoInvalido(
            "A troca exige o mesmo valor total do item, incluindo adicionais. "
            "Não há cobrança de diferença."
        )
    return {
        "nome": calculado.produto.nome,
        "preco_unitario": str(calculado.produto.preco_vigente),
        "adicionais": [
            {
                "id": opcao.adicional.id,
                "nome": opcao.adicional.nome_exibido,
                "acrescimo_preco": str(opcao.adicional.acrescimo_preco),
            }
            for opcao in calculado.adicionais
        ],
    }


def _total_item(item):
    return (
        item.preco_unitario_snapshot
        + sum(
            (adicional.acrescimo_preco_snapshot for adicional in item.adicionais.all()),
            Decimal("0.00"),
        )
    ) * item.quantidade


def _validar_comanda(pedido, unidade):
    comanda = (
        ComandaImpressao.objetos.por_unidade(unidade)
        .select_for_update()
        .filter(pedido=pedido)
        .first()
    )
    if comanda and comanda.enviada_em and not comanda.disparada_em:
        raise TransicaoPedidoInvalida(
            "A comanda está em envio. Aguarde o registro do disparo ou "
            "recupere a impressão antes de alterar os itens."
        )


def _valor_devolucao(pedido, item, unidade):
    removidos = (
        AjusteItemPedido.objetos.por_unidade(unidade)
        .filter(pedido=pedido, tipo="devolucao")
        .values_list("item_id", flat=True)
    )
    reservados = DevolucaoPix.objetos.por_unidade(unidade).filter(
        pedido=pedido
    ).aggregate(total=Sum("valor"))["total"] or Decimal("0.00")
    if not pedido.itens.exclude(pk__in=[*removidos, item.pk]).exists():
        return pedido.total - reservados
    desconto_proporcional = (
        pedido.desconto * _total_item(item) / pedido.subtotal
        if pedido.subtotal
        else Decimal("0.00")
    )
    return min(
        (_total_item(item) - desconto_proporcional).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        ),
        pedido.total - reservados,
    )


@transaction.atomic
def ajustar_item_pago(*, unidade, pedido_id, item_id, ator, entrada):
    pedido = _bloquear_pedido(pedido_id, unidade)
    _validar_permissao_operacional(ator, unidade, PAPEIS_QUE_CANCELAM)
    item = pedido.itens.filter(pk=item_id).first()
    if item is None:
        raise PedidoOperacionalNaoEncontrado("Item não encontrado neste pedido.")
    existente = (
        AjusteItemPedido.objetos.por_unidade(unidade)
        .filter(chave=entrada["chave"])
        .first()
    )
    dados = {**entrada, "chave": str(entrada["chave"])}
    if existente:
        if existente.item_id != item.id or existente.entrada != dados:
            raise TransicaoPedidoInvalida(
                "Esta autorização já foi usada em outra alteração. Confira o pedido."
            )
        return pedido
    if pedido.estado not in (
        EstadoPedido.CONFIRMADO,
        EstadoPedido.EM_PREPARO,
        EstadoPedido.PRONTO,
    ):
        raise TransicaoPedidoInvalida(
            "Ajustes só são permitidos antes da entrega de um pedido pago."
        )
    if not entrada["contato_confirmado"]:
        raise ItemPedidoInvalido(
            "Confirme o contato e o acordo com o cliente antes de alterar o pedido."
        )
    if (
        AjusteItemPedido.objetos.por_unidade(unidade)
        .filter(item=item, tipo="devolucao")
        .exists()
    ):
        raise TransicaoPedidoInvalida("Este item já foi retirado para devolução.")
    pagamento = (
        Pagamento.objetos.por_unidade(unidade)
        .select_for_update()
        .filter(pedido=pedido, estado=EstadoPagamento.APROVADO)
        .first()
    )
    if pagamento is None:
        raise TransicaoPedidoInvalida("O ajuste exige pagamento aprovado.")
    _validar_comanda(pedido, unidade)
    substituto = (
        _dados_substituto(unidade, item, entrada) if entrada["tipo"] == "troca" else {}
    )
    valor = (
        _valor_devolucao(pedido, item, unidade)
        if entrada["tipo"] == "devolucao"
        else Decimal("0.00")
    )
    if entrada["tipo"] == "devolucao" and valor <= 0:
        raise ItemPedidoInvalido("Não existe saldo pago para devolver neste item.")
    ajuste = AjusteItemPedido.objetos.por_unidade(unidade).create(
        unidade=unidade,
        pedido=pedido,
        item=item,
        ator=ator,
        chave=entrada["chave"],
        tipo=entrada["tipo"],
        motivo=entrada["motivo"],
        entrada=dados,
        substituto_snapshot=substituto,
    )
    EventoPedido.objects.create(
        pedido=pedido,
        ator=ator,
        tipo="item_trocado" if substituto else "devolucao_pix_solicitada",
        de_estado=pedido.estado,
        para_estado=pedido.estado,
        detalhes={
            "motivo": entrada["motivo"],
            "item_id": item.id,
            "nome_original": item.nome_snapshot,
            "substituto": substituto,
            "valor": str(valor),
            "contato_confirmado": True,
        },
    )
    _encaminhar_ajuste(pedido, unidade, pagamento, ajuste, valor, ator)
    from .servicos_impressao import enfileirar_correcao_comanda

    enfileirar_correcao_comanda(pedido)
    return pedido


def _encaminhar_ajuste(pedido, unidade, pagamento, ajuste, valor, ator):
    if ajuste.tipo == "devolucao":
        devolucao = DevolucaoPix.objetos.por_unidade(unidade).create(
            unidade=unidade,
            pedido=pedido,
            pagamento=pagamento,
            ajuste=ajuste,
            valor=valor,
        )
        from pagamentos.servicos_devolucoes import enfileirar_devolucao_pix

        transaction.on_commit(lambda: enfileirar_devolucao_pix(devolucao.id))
        removidos = (
            AjusteItemPedido.objetos.por_unidade(unidade)
            .filter(pedido=pedido, tipo="devolucao")
            .values_list("item_id", flat=True)
        )
        if not pedido.itens.exclude(pk__in=removidos).exists():
            _alterar_estado_e_registrar_evento(
                pedido=pedido,
                para_estado=EstadoPedido.CANCELADO,
                ator=ator,
                tipo_evento="pedido_cancelado_por_indisponibilidade",
                detalhes={"motivo": ajuste.motivo},
            )
    elif pedido.estado == EstadoPedido.PRONTO:
        _alterar_estado_e_registrar_evento(
            pedido=pedido,
            para_estado=EstadoPedido.EM_PREPARO,
            ator=ator,
            tipo_evento="preparo_reaberto_por_troca",
            detalhes={"motivo": ajuste.motivo},
        )
