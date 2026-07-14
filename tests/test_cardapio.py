from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from cardapio.models import Adicional, Categoria, GrupoAdicional, Produto
from cardapio.servicos import (
    LimitesDeSelecaoInvalidos,
    RecursoDeOutraUnidade,
    ValorMonetarioInvalido,
    criar_adicional,
    criar_grupo_adicional,
    criar_produto,
)
from unidades.models import Unidade


@pytest.mark.django_db
def test_produtos_de_uma_unidade_nao_aparecem_em_outra() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh-cardapio")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp-cardapio")
    categoria_bh = Categoria.objetos.sem_escopo().create(
        unidade=unidade_bh,
        nome="Cafés",
    )
    categoria_sp = Categoria.objetos.sem_escopo().create(
        unidade=unidade_sp,
        nome="Cafés",
    )
    produto_bh = criar_produto(
        unidade=unidade_bh,
        categoria=categoria_bh,
        nome="Coado mineiro",
        descricao="Café coado na hora.",
        preco=Decimal("9.50"),
    )
    criar_produto(
        unidade=unidade_sp,
        categoria=categoria_sp,
        nome="Coado paulista",
        descricao="Café coado na hora.",
        preco=Decimal("10.00"),
    )

    assert list(Produto.objetos.por_unidade(unidade_bh)) == [produto_bh]


@pytest.mark.django_db
def test_produto_nao_aceita_categoria_de_outra_unidade() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café Centro", slug="centro")
    unidade_sp = Unidade.objects.create(nome="Belô Café Vila", slug="vila")
    categoria_sp = Categoria.objetos.sem_escopo().create(
        unidade=unidade_sp,
        nome="Bebidas",
    )

    with pytest.raises(RecursoDeOutraUnidade, match="categoria"):
        criar_produto(
            unidade=unidade_bh,
            categoria=categoria_sp,
            nome="Cappuccino",
            descricao="",
            preco=Decimal("12.00"),
        )


@pytest.mark.django_db
def test_preco_de_produto_nao_pode_ser_negativo() -> None:
    unidade = Unidade.objects.create(nome="Belô Café Pampulha", slug="pampulha")
    categoria = Categoria.objetos.sem_escopo().create(
        unidade=unidade,
        nome="Salgados",
    )

    with pytest.raises(ValorMonetarioInvalido, match="preço"):
        criar_produto(
            unidade=unidade,
            categoria=categoria,
            nome="Pão de queijo",
            descricao="",
            preco=Decimal("-0.01"),
        )

    with pytest.raises(IntegrityError), transaction.atomic():
        Produto.objetos.sem_escopo().create(
            unidade=unidade,
            categoria=categoria,
            nome="Registro inválido",
            preco=Decimal("-0.01"),
        )


@pytest.mark.django_db
def test_grupo_e_adicional_pertencem_ao_cardapio_da_unidade() -> None:
    unidade = Unidade.objects.create(nome="Belô Café Savassi", slug="savassi-opcoes")
    categoria = Categoria.objetos.sem_escopo().create(
        unidade=unidade,
        nome="Lanches",
    )
    produto = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Misto quente",
        descricao="",
        preco=Decimal("18.00"),
    )
    grupo = criar_grupo_adicional(
        unidade=unidade,
        produto=produto,
        nome="Queijo",
        minimo_selecoes=1,
        maximo_selecoes=2,
    )
    adicional = criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Queijo extra",
        acrescimo_preco=Decimal("3.50"),
    )

    assert list(GrupoAdicional.objetos.por_unidade(unidade)) == [grupo]
    assert list(Adicional.objetos.por_unidade(unidade)) == [adicional]
    assert adicional.acrescimo_preco == Decimal("3.50")


@pytest.mark.django_db
def test_grupo_exige_limites_de_selecao_coerentes() -> None:
    unidade = Unidade.objects.create(nome="Belô Café Lourdes", slug="lourdes-opcoes")
    categoria = Categoria.objetos.sem_escopo().create(
        unidade=unidade,
        nome="Bebidas geladas",
    )
    produto = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Frappé",
        descricao="",
        preco=Decimal("16.00"),
    )

    with pytest.raises(LimitesDeSelecaoInvalidos):
        criar_grupo_adicional(
            unidade=unidade,
            produto=produto,
            nome="Coberturas",
            minimo_selecoes=2,
            maximo_selecoes=1,
        )


@pytest.mark.django_db
def test_adicional_nao_aceita_grupo_de_outra_unidade() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café Norte", slug="norte")
    unidade_sp = Unidade.objects.create(nome="Belô Café Sul", slug="sul")
    categoria_sp = Categoria.objetos.sem_escopo().create(
        unidade=unidade_sp,
        nome="Doces",
    )
    produto_sp = criar_produto(
        unidade=unidade_sp,
        categoria=categoria_sp,
        nome="Brownie",
        descricao="",
        preco=Decimal("14.00"),
    )
    grupo_sp = criar_grupo_adicional(
        unidade=unidade_sp,
        produto=produto_sp,
        nome="Acompanhamento",
        minimo_selecoes=0,
        maximo_selecoes=1,
    )

    with pytest.raises(RecursoDeOutraUnidade, match="grupo"):
        criar_adicional(
            unidade=unidade_bh,
            grupo=grupo_sp,
            nome="Sorvete",
            acrescimo_preco=Decimal("5.00"),
        )


@pytest.mark.django_db
def test_produtos_preservam_a_ordem_editorial_do_cardapio() -> None:
    unidade = Unidade.objects.create(nome="Belô Café Ordem", slug="ordem")
    categoria = Categoria.objetos.sem_escopo().create(
        unidade=unidade,
        nome="Cafés",
    )
    segundo = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Americano",
        descricao="",
        preco=Decimal("10.00"),
        ordem=2,
    )
    primeiro = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Espresso",
        descricao="",
        preco=Decimal("10.00"),
        ordem=1,
    )

    assert list(Produto.objetos.por_unidade(unidade)) == [primeiro, segundo]


@pytest.mark.django_db
def test_modelos_rejeitam_relacoes_cruzadas_entre_unidades_no_admin() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café Leste", slug="leste")
    unidade_sp = Unidade.objects.create(nome="Belô Café Oeste", slug="oeste")
    categoria_sp = Categoria.objetos.sem_escopo().create(
        unidade=unidade_sp,
        nome="Cafés",
    )
    produto_invalido = Produto(
        unidade=unidade_bh,
        categoria=categoria_sp,
        nome="Produto cruzado",
        preco=Decimal("10.00"),
    )

    with pytest.raises(ValidationError, match="categoria"):
        produto_invalido.full_clean(
            validate_unique=False,
            validate_constraints=False,
        )

    produto_sp = criar_produto(
        unidade=unidade_sp,
        categoria=categoria_sp,
        nome="Produto válido",
        descricao="",
        preco=Decimal("10.00"),
    )
    grupo_invalido = GrupoAdicional(
        unidade=unidade_bh,
        produto=produto_sp,
        nome="Grupo cruzado",
        minimo_selecoes=0,
        maximo_selecoes=1,
    )

    with pytest.raises(ValidationError, match="produto"):
        grupo_invalido.full_clean(
            validate_unique=False,
            validate_constraints=False,
        )

    grupo_sp = criar_grupo_adicional(
        unidade=unidade_sp,
        produto=produto_sp,
        nome="Grupo válido",
        minimo_selecoes=0,
        maximo_selecoes=1,
    )
    adicional_invalido = Adicional(
        unidade=unidade_bh,
        grupo=grupo_sp,
        nome="Adicional cruzado",
        acrescimo_preco=Decimal("1.00"),
    )

    with pytest.raises(ValidationError, match="grupo"):
        adicional_invalido.full_clean(
            validate_unique=False,
            validate_constraints=False,
        )
