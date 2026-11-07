from decimal import Decimal

import pytest
from django.core.management import call_command

from cardapio.models import Adicional, Categoria, GrupoAdicional, Produto
from cardapio.semeadura import (
    UnidadeDoCardapioNaoEncontrada,
    ler_cardapio_do_belo_cafe,
    semear_cardapio,
)
from unidades.models import Unidade

ESPRESSO = {
    "nome": "Espresso",
    "descricao": "Café especial 100% arábico.",
    "preco": "10.00",
    "chave_foto": "casa-de-teste/espresso.webp",
    "ordem": 1,
    "grupos_adicionais": [],
}

BOWL = {
    "nome": "Bowl",
    "descricao": "Escolha a proteína.",
    "preco": "0.00",
    "chave_foto": "",
    "ordem": 2,
    "grupos_adicionais": [
        {
            "nome": "Selecione a sua proteína",
            "minimo_selecoes": 1,
            "maximo_selecoes": 1,
            "adicionais": [
                {"nome": "Frango grelhado", "acrescimo_preco": "54.00"},
                {"nome": "Salmão curado", "acrescimo_preco": "65.00"},
            ],
        }
    ],
}


def cardapio_de(*produtos: dict, ordem_categoria: int = 1) -> dict:
    return {
        "unidades": [
            {
                "slug": "casa-de-teste",
                "categorias": [
                    {
                        "nome": "Cafés",
                        "ordem": ordem_categoria,
                        "produtos": list(produtos),
                    }
                ],
            }
        ]
    }


@pytest.fixture
def unidade() -> Unidade:
    return Unidade.objects.create(nome="Casa de teste", slug="casa-de-teste")


@pytest.mark.django_db
@pytest.mark.parametrize("chave", ["envios/bh/operador.webp", ""])
def test_reaplicar_catalogo_preserva_foto_personalizada_ou_removida(unidade, chave):
    semear_cardapio(cardapio_de(ESPRESSO))
    produto = Produto.objetos.por_unidade(unidade).get()
    produto.chave_foto = chave
    produto.foto_personalizada = True
    produto.save()
    semear_cardapio(cardapio_de(ESPRESSO))
    produto.refresh_from_db()
    assert produto.chave_foto == chave


@pytest.mark.django_db
def test_semeia_categorias_produtos_grupos_e_adicionais(unidade: Unidade) -> None:
    semear_cardapio(cardapio_de(ESPRESSO, BOWL))

    categoria = Categoria.objetos.por_unidade(unidade).get()
    espresso, bowl = Produto.objetos.por_unidade(unidade).order_by("ordem")
    grupo = GrupoAdicional.objetos.por_unidade(unidade).get()

    assert (categoria.nome, categoria.ordem) == ("Cafés", 1)
    assert espresso.nome == "Espresso"
    assert espresso.preco == Decimal("10.00")
    assert espresso.chave_foto == "casa-de-teste/espresso.webp"
    assert espresso.categoria == categoria
    assert (grupo.produto, grupo.minimo_selecoes, grupo.maximo_selecoes) == (bowl, 1, 1)
    assert sorted(
        Adicional.objetos.por_unidade(unidade).values_list("nome", "acrescimo_preco")
    ) == [("Frango grelhado", Decimal("54.00")), ("Salmão curado", Decimal("65.00"))]


@pytest.mark.django_db
def test_semeadura_repetida_preserva_a_identidade_dos_registros(
    unidade: Unidade,
) -> None:
    semear_cardapio(cardapio_de(ESPRESSO, BOWL))
    identificadores = sorted(
        Produto.objetos.por_unidade(unidade).values_list("id", flat=True)
    )

    resumos = semear_cardapio(cardapio_de(ESPRESSO, BOWL))

    assert (
        sorted(Produto.objetos.por_unidade(unidade).values_list("id", flat=True))
        == identificadores
    )
    assert resumos[0].produtos_criados == 0
    assert resumos[0].produtos_removidos == 0
    assert resumos[0].adicionais_criados == 0


@pytest.mark.django_db
def test_atualiza_preco_descricao_e_foto_de_produto_existente(
    unidade: Unidade,
) -> None:
    semear_cardapio(cardapio_de(ESPRESSO))
    reajustado = {
        **ESPRESSO,
        "descricao": "Agora com grão da safra nova.",
        "preco": "12.50",
        "chave_foto": "casa-de-teste/espresso-novo.webp",
        "ordem": 3,
    }

    resumos = semear_cardapio(cardapio_de(reajustado, ordem_categoria=2))

    espresso = Produto.objetos.por_unidade(unidade).get(nome="Espresso")

    assert espresso.preco == Decimal("12.50")
    assert espresso.descricao == "Agora com grão da safra nova."
    assert espresso.chave_foto == "casa-de-teste/espresso-novo.webp"
    assert espresso.ordem == 3
    assert Categoria.objetos.por_unidade(unidade).get().ordem == 2
    assert resumos[0].produtos_atualizados == 1


@pytest.mark.django_db
def test_remove_produto_que_saiu_do_cardapio(unidade: Unidade) -> None:
    semear_cardapio(cardapio_de(ESPRESSO, BOWL))

    resumos = semear_cardapio(cardapio_de(ESPRESSO))

    assert list(
        Produto.objetos.por_unidade(unidade).values_list("nome", flat=True)
    ) == ["Espresso"]
    assert GrupoAdicional.objetos.por_unidade(unidade).count() == 0
    assert Adicional.objetos.por_unidade(unidade).count() == 0
    assert resumos[0].produtos_removidos == 1


@pytest.mark.django_db
def test_remove_categoria_que_saiu_do_cardapio(unidade: Unidade) -> None:
    Categoria.objetos.sem_escopo().create(unidade=unidade, nome="Antiga", ordem=9)

    resumos = semear_cardapio(cardapio_de(ESPRESSO))

    assert list(
        Categoria.objetos.por_unidade(unidade).values_list("nome", flat=True)
    ) == ["Cafés"]
    assert resumos[0].categorias_removidas == 1


@pytest.mark.django_db
def test_remove_adicional_que_saiu_do_grupo(unidade: Unidade) -> None:
    semear_cardapio(cardapio_de(BOWL))
    grupo_enxuto = {
        **BOWL["grupos_adicionais"][0],
        "adicionais": [{"nome": "Frango grelhado", "acrescimo_preco": "56.00"}],
    }

    resumos = semear_cardapio(
        cardapio_de({**BOWL, "grupos_adicionais": [grupo_enxuto]})
    )

    assert list(
        Adicional.objetos.por_unidade(unidade).values_list("nome", "acrescimo_preco")
    ) == [("Frango grelhado", Decimal("56.00"))]
    assert resumos[0].adicionais_removidos == 1
    assert resumos[0].adicionais_atualizados == 1


@pytest.mark.django_db
def test_simulacao_nao_toca_no_banco(unidade: Unidade) -> None:
    resumos = semear_cardapio(cardapio_de(ESPRESSO, BOWL), apenas_simular=True)

    assert Categoria.objetos.por_unidade(unidade).count() == 0
    assert Produto.objetos.por_unidade(unidade).count() == 0
    assert (resumos[0].categorias_criadas, resumos[0].produtos_criados) == (1, 2)


@pytest.mark.django_db
def test_recusa_cardapio_de_unidade_inexistente() -> None:
    with pytest.raises(UnidadeDoCardapioNaoEncontrada, match="casa-de-teste"):
        semear_cardapio(cardapio_de(ESPRESSO))


@pytest.mark.django_db
def test_nao_mistura_o_cardapio_entre_unidades(unidade: Unidade) -> None:
    outra = Unidade.objects.create(nome="Outra casa", slug="outra-casa")

    semear_cardapio(cardapio_de(ESPRESSO))

    assert Produto.objetos.por_unidade(unidade).count() == 1
    assert Categoria.objetos.por_unidade(outra).count() == 0
    assert Produto.objetos.por_unidade(outra).count() == 0


@pytest.mark.django_db
def test_comando_aplica_o_cardapio_do_belo_cafe() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    unidade_sp = Unidade.objects.create(nome="Café Belô SP", slug="sp")

    call_command("semear_cardapio")

    assert Categoria.objetos.por_unidade(unidade_bh).count() == 23
    assert Produto.objetos.por_unidade(unidade_bh).count() == 123
    assert Categoria.objetos.por_unidade(unidade_sp).count() == 22
    assert Produto.objetos.por_unidade(unidade_sp).count() == 164


@pytest.mark.django_db
def test_comando_aceita_uma_unidade_por_vez() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    unidade_sp = Unidade.objects.create(nome="Café Belô SP", slug="sp")

    call_command("semear_cardapio", "--unidade", "bh")

    assert Produto.objetos.por_unidade(unidade_bh).count() > 0
    assert Produto.objetos.por_unidade(unidade_sp).count() == 0


def test_cardapio_do_belo_cafe_descreve_as_duas_casas() -> None:
    cardapio = ler_cardapio_do_belo_cafe()

    assert [unidade["slug"] for unidade in cardapio["unidades"]] == ["bh", "sp"]
    assert cardapio["procedencia"]["consultado_em"]


def test_cardapio_bh_retira_os_produtos_solicitados_em_3_de_novembro() -> None:
    retirados = {
        "Brunch Belô",
        "Belô Jour",
        "Rabanada Original",
        "Pavê de Vó",
        "Belônoffee",
        "Shake Proteico",
        "Espresso",
        "Espresso Duplo",
        "Espresso Carioca",
        "Prensa Francesa",
        "Mochaccino",
        "Caramel Latte",
        "Latte",
        "Nutellinha",
        "Milk shake Belô",
        "Frappé de Nutella",
        "Frappé Doce de Leite",
        "Iced Coffee",
        "Iced Coffee Caramel Salgado",
        "Long Neck",
        "Waffle De Pão De Queijo Recheado",
        "Brusquetas Cremosas",
        "Salada Belô",
        "Bowl 3",
        "Galinhada Belô",
        "Pirarucu Belô",
        "Risoto Pomodoro Al Mare",
        "Salada Especial Com Hamburguer Falafel",
        "Affogato Mineiro",
        "Belozinho Kids",
        "Creme Brulée De Doce De Leite",
        "Cappuccino 70%",
    }
    cardapio = ler_cardapio_do_belo_cafe()
    bh, sp = cardapio["unidades"]
    nomes_bh = {
        produto["nome"]
        for categoria in bh["categorias"]
        for produto in categoria["produtos"]
    }

    assert not nomes_bh & retirados
    assert not nomes_bh & {
        "Arroz de Galinha Preguento",
        "Pavê de Amendoim com capuccino.",
    }
    assert "Cappuccino Cremoso" in nomes_bh
    assert sum(len(categoria["produtos"]) for categoria in sp["categorias"]) == 164


def test_cardapio_bh_respeita_os_ajustes_solicitados_em_7_de_novembro() -> None:
    bh = ler_cardapio_do_belo_cafe()["unidades"][0]
    produtos = {
        produto["nome"]: produto
        for categoria in bh["categorias"]
        for produto in categoria["produtos"]
    }

    assert {
        "Matcha Latte",
        "Cappuccino Gelado com Creme",
        "Chocolate Gelado",
        "Iced Matcha",
        "Tortas e Doces Belô",
    }.isdisjoint(produtos)
    assert produtos["Tostada Probiótica"]["preco"] == "47.00"
    assert produtos["Salada Belô Fresh"]["preco"] == "67.00"
    assert produtos["Brownie"]["descricao"] == "Brownie"
    assert produtos["Brigadeiros da casa"]["descricao"] == ""
    assert produtos["Ovos mexidos cremosos"]["descricao"] == ""


def test_cardapio_do_belo_cafe_cabe_no_modelo() -> None:
    cardapio = ler_cardapio_do_belo_cafe()

    for unidade in cardapio["unidades"]:
        nomes_de_categoria = [categoria["nome"] for categoria in unidade["categorias"]]

        assert len(nomes_de_categoria) == len(set(nomes_de_categoria))

        for categoria in unidade["categorias"]:
            assert 0 < len(categoria["nome"]) <= 100
            assert categoria["produtos"]

            nomes_de_produto = [produto["nome"] for produto in categoria["produtos"]]

            assert len(nomes_de_produto) == len(set(nomes_de_produto))

            for produto in categoria["produtos"]:
                assert 0 < len(produto["nome"]) <= 140
                assert Decimal(produto["preco"]) >= Decimal("0.00")
                assert len(produto["chave_foto"]) <= 240
                if produto["chave_foto"]:
                    assert produto["chave_foto"].startswith(f"{unidade['slug']}/")
                    assert produto["chave_foto"].endswith(".webp")

                for grupo in produto["grupos_adicionais"]:
                    assert 0 < len(grupo["nome"]) <= 100
                    assert grupo["maximo_selecoes"] >= 1
                    assert grupo["minimo_selecoes"] <= grupo["maximo_selecoes"]
                    assert len(grupo["adicionais"]) >= grupo["minimo_selecoes"]

                    for adicional in grupo["adicionais"]:
                        assert 0 < len(adicional["nome"]) <= 100
                        assert Decimal(adicional["acrescimo_preco"]) >= Decimal("0.00")


def test_produto_sem_preco_proprio_exige_escolher_um_adicional() -> None:
    cardapio = ler_cardapio_do_belo_cafe()

    for unidade in cardapio["unidades"]:
        for categoria in unidade["categorias"]:
            for produto in categoria["produtos"]:
                if Decimal(produto["preco"]) > 0 or not produto["grupos_adicionais"]:
                    continue

                assert any(
                    grupo["minimo_selecoes"] >= 1
                    for grupo in produto["grupos_adicionais"]
                ), f"{unidade['slug']}/{produto['nome']} entraria no carrinho por zero"
