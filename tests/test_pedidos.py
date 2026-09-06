from datetime import date
from decimal import Decimal

import pytest
from django.contrib import admin
from django.db import IntegrityError, transaction

from cardapio.models import Categoria
from cardapio.servicos import criar_adicional, criar_grupo_adicional, criar_produto
from pedidos.models import EstadoPedido, Pedido, TipoEntrega
from pedidos.servicos import (
    ConfiguracaoFreteInvalida,
    EnderecoEntregaInvalido,
    ItemPedidoInvalido,
    ItemSolicitado,
    SelecaoAdicionaisInvalida,
    TipoAtendimentoIndisponivel,
    criar_pedido,
)
from unidades.escopo import ConsultaSemEscopoDeUnidade
from unidades.models import ModoFrete, Unidade


def _criar_produto_com_adicional(
    unidade: Unidade,
    *,
    preco: str = "20.00",
):
    categoria = Categoria.objetos.sem_escopo().create(
        unidade=unidade,
        nome="Pratos",
    )
    produto = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Bowl da casa",
        descricao="",
        preco=Decimal(preco),
    )
    grupo = criar_grupo_adicional(
        unidade=unidade,
        produto=produto,
        nome="Escolha uma proteína",
        minimo_selecoes=1,
        maximo_selecoes=1,
    )
    adicional = criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Frango",
        acrescimo_preco=Decimal("5.00"),
    )
    return produto, adicional


def _endereco_entrega() -> dict[str, str]:
    return {
        "cep": "30110-000",
        "logradouro": "Rua da Bahia",
        "numero": "100",
        "complemento": "Sala 2",
        "bairro": "Centro",
        "cidade": "Belo Horizonte",
    }


@pytest.mark.django_db
def test_criar_pedido_recalcula_totais_e_congela_snapshots() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh",
        modo_frete=ModoFrete.FIXO,
        valor_frete=Decimal("8.50"),
        tempo_estimado_entrega_min=45,
    )
    produto, adicional = _criar_produto_com_adicional(unidade)

    pedido = criar_pedido(
        unidade=unidade,
        tipo_entrega=TipoEntrega.ENTREGA,
        cliente_nome="  Maria Silva  ",
        cliente_telefone="(31) 99999-9999",
        endereco=_endereco_entrega(),
        itens=[
            ItemSolicitado(
                produto_id=produto.id,
                quantidade=2,
                adicionais_ids=(adicional.id,),
                observacao="Sem cebola",
            )
        ],
        data_referencia=date(2026, 7, 14),
    )

    assert pedido.estado == EstadoPedido.CRIADO
    assert pedido.numero == "BH-001"
    assert pedido.data_operacional == date(2026, 7, 14)
    assert pedido.cliente_nome == "Maria Silva"
    assert pedido.cliente_telefone == "+5531999999999"
    assert pedido.subtotal == Decimal("50.00")
    assert pedido.desconto == Decimal("0.00")
    assert pedido.taxa_entrega == Decimal("8.50")
    assert pedido.total == Decimal("58.50")
    assert pedido.tempo_estimado_min == 45
    assert pedido.codigo_publico
    assert pedido.codigo_publico != str(pedido.id)

    item = pedido.itens.get()
    adicional_snapshot = item.adicionais.get()
    assert item.nome_snapshot == "Bowl da casa"
    assert item.categoria_nome_snapshot == "Pratos"
    assert item.preco_unitario_snapshot == Decimal("20.00")
    assert item.quantidade == 2
    assert item.observacao == "Sem cebola"
    assert adicional_snapshot.nome_snapshot == "Frango"
    assert adicional_snapshot.acrescimo_preco_snapshot == Decimal("5.00")
    assert pedido.eventos.get().tipo == "pedido_criado"

    produto.nome = "Nome alterado"
    produto.preco = Decimal("99.00")
    produto.save(update_fields=["nome", "preco"])
    adicional.nome = "Adicional alterado"
    adicional.acrescimo_preco = Decimal("30.00")
    adicional.save(update_fields=["nome", "acrescimo_preco"])

    item.refresh_from_db()
    adicional_snapshot.refresh_from_db()
    pedido.refresh_from_db()
    assert item.nome_snapshot == "Bowl da casa"
    assert item.preco_unitario_snapshot == Decimal("20.00")
    assert adicional_snapshot.nome_snapshot == "Frango"
    assert adicional_snapshot.acrescimo_preco_snapshot == Decimal("5.00")
    assert pedido.total == Decimal("58.50")


@pytest.mark.django_db
def test_numeracao_e_sequencial_por_unidade_e_dia() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp")
    produto_bh, adicional_bh = _criar_produto_com_adicional(unidade_bh)
    produto_sp, adicional_sp = _criar_produto_com_adicional(unidade_sp)
    data_referencia = date(2026, 7, 14)

    def criar(unidade, produto, adicional):
        return criar_pedido(
            unidade=unidade,
            tipo_entrega=TipoEntrega.RETIRADA,
            cliente_nome="Cliente",
            cliente_telefone="+5531999999999",
            itens=[ItemSolicitado(produto.id, 1, (adicional.id,))],
            data_referencia=data_referencia,
        )

    primeiro_bh = criar(unidade_bh, produto_bh, adicional_bh)
    segundo_bh = criar(unidade_bh, produto_bh, adicional_bh)
    primeiro_sp = criar(unidade_sp, produto_sp, adicional_sp)

    assert primeiro_bh.numero == "BH-001"
    assert segundo_bh.numero == "BH-002"
    assert primeiro_sp.numero == "SP-001"


@pytest.mark.django_db
def test_pedido_rejeita_produto_de_outra_unidade_sem_persistir_parcialmente() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp")
    produto_sp, adicional_sp = _criar_produto_com_adicional(unidade_sp)

    with pytest.raises(ItemPedidoInvalido, match="produto"):
        criar_pedido(
            unidade=unidade_bh,
            tipo_entrega=TipoEntrega.RETIRADA,
            cliente_nome="Cliente",
            cliente_telefone="+5531999999999",
            itens=[ItemSolicitado(produto_sp.id, 1, (adicional_sp.id,))],
            data_referencia=date(2026, 7, 14),
        )

    assert Pedido.objetos.sem_escopo().count() == 0


@pytest.mark.django_db
def test_pedido_exige_selecao_minima_e_rejeita_adicional_duplicado() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    produto, adicional = _criar_produto_com_adicional(unidade)

    with pytest.raises(SelecaoAdicionaisInvalida, match="mínimo"):
        criar_pedido(
            unidade=unidade,
            tipo_entrega=TipoEntrega.RETIRADA,
            cliente_nome="Cliente",
            cliente_telefone="+5531999999999",
            itens=[ItemSolicitado(produto.id, 1)],
        )

    with pytest.raises(SelecaoAdicionaisInvalida, match="duplicado"):
        criar_pedido(
            unidade=unidade,
            tipo_entrega=TipoEntrega.RETIRADA,
            cliente_nome="Cliente",
            cliente_telefone="+5531999999999",
            itens=[ItemSolicitado(produto.id, 1, (adicional.id, adicional.id))],
        )


@pytest.mark.django_db
def test_entrega_exige_endereco_e_modo_habilitado_na_unidade() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh",
        aceita_retirada=True,
        aceita_entrega=False,
    )
    produto, adicional = _criar_produto_com_adicional(unidade)
    itens = [ItemSolicitado(produto.id, 1, (adicional.id,))]

    with pytest.raises(TipoAtendimentoIndisponivel, match="entrega"):
        criar_pedido(
            unidade=unidade,
            tipo_entrega=TipoEntrega.ENTREGA,
            cliente_nome="Cliente",
            cliente_telefone="+5531999999999",
            endereco=_endereco_entrega(),
            itens=itens,
        )

    unidade.aceita_entrega = True
    unidade.save(update_fields=["aceita_entrega"])

    with pytest.raises(EnderecoEntregaInvalido, match="endereço"):
        criar_pedido(
            unidade=unidade,
            tipo_entrega=TipoEntrega.ENTREGA,
            cliente_nome="Cliente",
            cliente_telefone="+5531999999999",
            itens=itens,
        )


@pytest.mark.django_db
def test_retirada_nao_cobra_frete_e_usa_estimativa_propria() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh",
        modo_frete=ModoFrete.FIXO,
        valor_frete=Decimal("12.00"),
        tempo_estimado_retirada_min=18,
    )
    produto, adicional = _criar_produto_com_adicional(unidade, preco="10.00")

    pedido = criar_pedido(
        unidade=unidade,
        tipo_entrega=TipoEntrega.RETIRADA,
        cliente_nome="Cliente",
        cliente_telefone="+5531999999999",
        itens=[ItemSolicitado(produto.id, 1, (adicional.id,))],
    )

    assert pedido.subtotal == Decimal("15.00")
    assert pedido.taxa_entrega == Decimal("0.00")
    assert pedido.total == Decimal("15.00")
    assert pedido.tempo_estimado_min == 18
    assert pedido.endereco == {}


@pytest.mark.django_db
def test_frete_por_faixa_e_calculado_com_o_subtotal_recalculado() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh",
        modo_frete=ModoFrete.POR_FAIXA,
        faixas_frete=[
            {"ate_subtotal": "50.00", "valor": "8.00"},
            {"ate_subtotal": "100.00", "valor": "4.00"},
        ],
    )
    produto, adicional = _criar_produto_com_adicional(unidade, preco="55.00")

    pedido = criar_pedido(
        unidade=unidade,
        tipo_entrega=TipoEntrega.ENTREGA,
        cliente_nome="Cliente",
        cliente_telefone="+5531999999999",
        endereco=_endereco_entrega(),
        itens=[ItemSolicitado(produto.id, 1, (adicional.id,))],
    )

    assert pedido.subtotal == Decimal("60.00")
    assert pedido.taxa_entrega == Decimal("4.00")
    assert pedido.total == Decimal("64.00")


@pytest.mark.django_db
def test_frete_por_faixa_rejeita_configuracao_negativa() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh",
        modo_frete=ModoFrete.POR_FAIXA,
        faixas_frete=[
            {"ate_subtotal": "50.00", "valor": "-1.00"},
            {"ate_subtotal": "100.00", "valor": "4.00"},
        ],
    )
    produto, adicional = _criar_produto_com_adicional(unidade, preco="20.00")

    with pytest.raises(ConfiguracaoFreteInvalida, match="inválidas"):
        criar_pedido(
            unidade=unidade,
            tipo_entrega=TipoEntrega.ENTREGA,
            cliente_nome="Cliente",
            cliente_telefone="+5531999999999",
            endereco=_endereco_entrega(),
            itens=[ItemSolicitado(produto.id, 1, (adicional.id,))],
        )


@pytest.mark.django_db
def test_frete_fixo_rejeita_valor_negativo() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh",
        modo_frete=ModoFrete.FIXO,
        valor_frete=Decimal("-1.00"),
    )
    produto, adicional = _criar_produto_com_adicional(unidade)

    with pytest.raises(ConfiguracaoFreteInvalida, match="fixo"):
        criar_pedido(
            unidade=unidade,
            tipo_entrega=TipoEntrega.ENTREGA,
            cliente_nome="Cliente",
            cliente_telefone="+5531999999999",
            endereco=_endereco_entrega(),
            itens=[ItemSolicitado(produto.id, 1, (adicional.id,))],
        )


@pytest.mark.django_db
def test_consulta_de_pedidos_exige_escopo_da_unidade() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    produto, adicional = _criar_produto_com_adicional(unidade)
    pedido = criar_pedido(
        unidade=unidade,
        tipo_entrega=TipoEntrega.RETIRADA,
        cliente_nome="Cliente",
        cliente_telefone="+5531999999999",
        itens=[ItemSolicitado(produto.id, 1, (adicional.id,))],
    )

    assert list(Pedido.objetos.por_unidade(unidade)) == [pedido]
    with pytest.raises(ConsultaSemEscopoDeUnidade):
        Pedido.objetos.all()


@pytest.mark.django_db
def test_banco_rejeita_total_incoerente() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")

    with pytest.raises(IntegrityError), transaction.atomic():
        Pedido.objetos.sem_escopo().create(
            unidade=unidade,
            numero="BH-001",
            data_operacional=date(2026, 7, 14),
            estado=EstadoPedido.CRIADO,
            tipo_entrega=TipoEntrega.RETIRADA,
            cliente_nome="Cliente",
            cliente_telefone="+5531999999999",
            subtotal=Decimal("10.00"),
            desconto=Decimal("0.00"),
            taxa_entrega=Decimal("0.00"),
            total=Decimal("99.00"),
            tempo_estimado_min=20,
        )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("estado", "tipo_entrega"),
    [
        ("invalido", TipoEntrega.RETIRADA),
        (EstadoPedido.CRIADO, "invalido"),
    ],
)
def test_banco_rejeita_estado_e_tipo_de_entrega_invalidos(
    estado: str,
    tipo_entrega: str,
) -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")

    with pytest.raises(IntegrityError), transaction.atomic():
        Pedido.objetos.sem_escopo().create(
            unidade=unidade,
            numero="BH-001",
            data_operacional=date(2026, 7, 14),
            estado=estado,
            tipo_entrega=tipo_entrega,
            cliente_nome="Cliente",
            cliente_telefone="+5531999999999",
            subtotal=Decimal("10.00"),
            desconto=Decimal("0.00"),
            taxa_entrega=Decimal("0.00"),
            total=Decimal("10.00"),
            tempo_estimado_min=20,
        )


@pytest.mark.django_db
def test_admin_de_pedidos_e_somente_para_consulta() -> None:
    administrador = admin.site._registry[Pedido]

    assert not administrador.has_add_permission(request=None)
    assert not administrador.has_change_permission(request=None)
    assert not administrador.has_delete_permission(request=None)
