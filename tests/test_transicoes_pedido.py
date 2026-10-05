from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model

from pedidos.models import EstadoPedido, Pedido, TipoEntrega
from pedidos.servicos import (
    CancelamentoAguardaPagamento,
    MotivoCancelamentoObrigatorio,
    PedidoOperacionalNaoEncontrado,
    PermissaoOperacionalNegada,
    TransicaoPedidoInvalida,
    cancelar_pedido,
    transicionar_pedido,
)
from unidades.models import (
    PapelUsuarioUnidade,
    Unidade,
    VinculoUsuarioUnidade,
)


def _criar_pedido(unidade: Unidade, estado: str) -> Pedido:
    proximo_numero = Pedido.objetos.por_unidade(unidade).count() + 1
    return Pedido.objetos.sem_escopo().create(
        unidade=unidade,
        numero=f"{unidade.slug.upper()}-{proximo_numero:03d}",
        data_operacional=date(2026, 7, 14),
        estado=estado,
        tipo_entrega=TipoEntrega.RETIRADA,
        cliente_nome="Cliente",
        cliente_telefone="+5531999999999",
        subtotal=Decimal("10.00"),
        desconto=Decimal("0.00"),
        taxa_entrega=Decimal("0.00"),
        total=Decimal("10.00"),
        tempo_estimado_min=20,
    )


def _criar_operador(
    unidade: Unidade,
    *,
    papel: str,
    vinculo_ativo: bool = True,
    usuario_ativo: bool = True,
):
    usuario = get_user_model().objects.create_user(
        username=f"operador-{unidade.slug}-{papel}-{VinculoUsuarioUnidade.objects.count()}",
        is_active=usuario_ativo,
    )
    VinculoUsuarioUnidade.objects.create(
        usuario=usuario,
        unidade=unidade,
        papel=papel,
        ativo=vinculo_ativo,
    )
    return usuario


@pytest.mark.django_db
def test_atendente_opera_e_gerencia_dispara_pronto_com_autoria() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )
    pedido = _criar_pedido(unidade, EstadoPedido.CONFIRMADO)
    atendente = _criar_operador(unidade, papel=PapelUsuarioUnidade.ATENDENTE)
    gerente = _criar_operador(unidade, papel=PapelUsuarioUnidade.GERENTE_UNIDADE)

    em_preparo = transicionar_pedido(
        pedido_id=pedido.id,
        unidade=unidade,
        para_estado=EstadoPedido.EM_PREPARO,
        ator=atendente,
    )
    pronto = transicionar_pedido(
        pedido_id=pedido.id,
        unidade=unidade,
        para_estado=EstadoPedido.PRONTO,
        ator=gerente,
    )
    concluido = transicionar_pedido(
        pedido_id=pedido.id,
        unidade=unidade,
        para_estado=EstadoPedido.CONCLUIDO,
        ator=atendente,
    )

    assert em_preparo.estado == EstadoPedido.EM_PREPARO
    assert pronto.estado == EstadoPedido.PRONTO
    assert concluido.estado == EstadoPedido.CONCLUIDO
    eventos = list(pedido.eventos.order_by("id"))
    assert [evento.tipo for evento in eventos] == [
        "estado_alterado",
        "estado_alterado",
        "estado_alterado",
    ]
    assert [evento.de_estado for evento in eventos] == [
        EstadoPedido.CONFIRMADO,
        EstadoPedido.EM_PREPARO,
        EstadoPedido.PRONTO,
    ]
    assert [evento.para_estado for evento in eventos] == [
        EstadoPedido.EM_PREPARO,
        EstadoPedido.PRONTO,
        EstadoPedido.CONCLUIDO,
    ]
    assert [evento.ator for evento in eventos] == [atendente, gerente, atendente]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("vinculo_ativo", "usuario_ativo"),
    [(False, True), (True, False)],
)
def test_operador_inativo_nao_transiciona_pedido(
    vinculo_ativo: bool,
    usuario_ativo: bool,
) -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )
    pedido = _criar_pedido(unidade, EstadoPedido.CONFIRMADO)
    operador = _criar_operador(
        unidade,
        papel=PapelUsuarioUnidade.ATENDENTE,
        vinculo_ativo=vinculo_ativo,
        usuario_ativo=usuario_ativo,
    )

    with pytest.raises(PermissaoOperacionalNegada):
        transicionar_pedido(
            pedido_id=pedido.id,
            unidade=unidade,
            para_estado=EstadoPedido.EM_PREPARO,
            ator=operador,
        )

    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONFIRMADO
    assert pedido.eventos.count() == 0


@pytest.mark.django_db
def test_autorizacao_revalida_no_banco_se_o_usuario_foi_desativado() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )
    pedido = _criar_pedido(unidade, EstadoPedido.CONFIRMADO)
    operador_desatualizado = _criar_operador(
        unidade,
        papel=PapelUsuarioUnidade.ATENDENTE,
    )
    get_user_model().objects.filter(id=operador_desatualizado.id).update(
        is_active=False
    )

    with pytest.raises(PermissaoOperacionalNegada):
        transicionar_pedido(
            pedido_id=pedido.id,
            unidade=unidade,
            para_estado=EstadoPedido.EM_PREPARO,
            ator=operador_desatualizado,
        )

    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONFIRMADO
    assert pedido.eventos.count() == 0


@pytest.mark.django_db
def test_operador_de_outra_unidade_nao_encontra_o_pedido() -> None:
    unidade_bh = Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp")
    pedido_bh = _criar_pedido(unidade_bh, EstadoPedido.CONFIRMADO)
    operador_sp = _criar_operador(
        unidade_sp,
        papel=PapelUsuarioUnidade.GERENTE_UNIDADE,
    )

    with pytest.raises(PedidoOperacionalNaoEncontrado):
        transicionar_pedido(
            pedido_id=pedido_bh.id,
            unidade=unidade_sp,
            para_estado=EstadoPedido.EM_PREPARO,
            ator=operador_sp,
        )

    pedido_bh.refresh_from_db()
    assert pedido_bh.estado == EstadoPedido.CONFIRMADO


@pytest.mark.django_db
def test_confirmacao_manual_e_salto_de_estado_sao_bloqueados() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )
    gerente = _criar_operador(
        unidade,
        papel=PapelUsuarioUnidade.GERENTE_UNIDADE,
    )
    pedido_criado = _criar_pedido(unidade, EstadoPedido.CRIADO)

    with pytest.raises(TransicaoPedidoInvalida, match="pagamento online"):
        transicionar_pedido(
            pedido_id=pedido_criado.id,
            unidade=unidade,
            para_estado=EstadoPedido.CONFIRMADO,
            ator=gerente,
        )

    pedido_confirmado = _criar_pedido(unidade, EstadoPedido.CONFIRMADO)
    with pytest.raises(TransicaoPedidoInvalida, match=r"confirmado.*pronto"):
        transicionar_pedido(
            pedido_id=pedido_confirmado.id,
            unidade=unidade,
            para_estado=EstadoPedido.PRONTO,
            ator=gerente,
        )


@pytest.mark.django_db
def test_repetir_transicao_revalida_estado_persistido_e_nao_duplica_evento() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )
    pedido = _criar_pedido(unidade, EstadoPedido.CONFIRMADO)
    atendente = _criar_operador(unidade, papel=PapelUsuarioUnidade.ATENDENTE)

    transicionar_pedido(
        pedido_id=pedido.id,
        unidade=unidade,
        para_estado=EstadoPedido.EM_PREPARO,
        ator=atendente,
    )
    with pytest.raises(TransicaoPedidoInvalida, match=r"em_preparo.*em_preparo"):
        transicionar_pedido(
            pedido_id=pedido.id,
            unidade=unidade,
            para_estado=EstadoPedido.EM_PREPARO,
            ator=atendente,
        )

    assert pedido.eventos.count() == 1


@pytest.mark.django_db
def test_cancelamento_de_pedido_criado_exige_gerente_e_motivo() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )
    pedido = _criar_pedido(unidade, EstadoPedido.CRIADO)
    atendente = _criar_operador(unidade, papel=PapelUsuarioUnidade.ATENDENTE)
    gerente = _criar_operador(
        unidade,
        papel=PapelUsuarioUnidade.GERENTE_UNIDADE,
    )

    with pytest.raises(PermissaoOperacionalNegada):
        cancelar_pedido(
            pedido_id=pedido.id,
            unidade=unidade,
            ator=atendente,
            motivo="Cliente desistiu",
        )

    with pytest.raises(MotivoCancelamentoObrigatorio):
        cancelar_pedido(
            pedido_id=pedido.id,
            unidade=unidade,
            ator=gerente,
            motivo="   ",
        )

    cancelado = cancelar_pedido(
        pedido_id=pedido.id,
        unidade=unidade,
        ator=gerente,
        motivo="  Cliente desistiu  ",
    )

    assert cancelado.estado == EstadoPedido.CANCELADO
    evento = pedido.eventos.get()
    assert evento.tipo == "pedido_cancelado"
    assert evento.de_estado == EstadoPedido.CRIADO
    assert evento.para_estado == EstadoPedido.CANCELADO
    assert evento.ator == gerente
    assert evento.detalhes == {"motivo": "Cliente desistiu"}


@pytest.mark.django_db
def test_cancelamento_de_pedido_confirmado_aguarda_estorno_online() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )
    pedido = _criar_pedido(unidade, EstadoPedido.CONFIRMADO)
    administrador = _criar_operador(
        unidade,
        papel=PapelUsuarioUnidade.ADMIN_GERAL,
    )

    with pytest.raises(CancelamentoAguardaPagamento, match="estorno online"):
        cancelar_pedido(
            pedido_id=pedido.id,
            unidade=unidade,
            ator=administrador,
            motivo="Problema operacional",
        )

    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONFIRMADO
    assert pedido.eventos.count() == 0
