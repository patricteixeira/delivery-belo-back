import json
from decimal import Decimal
from pathlib import Path

import pytest
from django.test import Client

from cardapio.models import Adicional, Produto
from cardapio.semeadura import ler_cardapio_do_belo_cafe, semear_cardapio
from pedidos.models import TipoEntrega
from pedidos.servicos import ItemPedidoInvalido, ItemSolicitado, criar_pedido
from tests.test_semeadura_cardapio import BOWL, ESPRESSO, cardapio_de
from unidades.models import Unidade


def produtos_da_origem(menus):
    for menu in menus:
        yield from menu.get("menuItems", [])
        yield from produtos_da_origem(menu.get("menus", []))


def texto(valor):
    if isinstance(valor, dict):
        valor = valor.get("pt", "")
    return " ".join((valor or "").split())


def test_todos_os_produtos_bh_refletem_textos_precos_e_fotos_da_origem():
    fonte = json.loads(
        (Path(__file__).parent / "fixtures/livemenu-bh-2026-09-09.json").read_text(
            encoding="utf-8"
        )
    )
    cardapio = ler_cardapio_do_belo_cafe()
    unidade = cardapio["unidades"][0]
    produtos = {
        produto["nome"]: produto
        for categoria in unidade["categorias"]
        for produto in categoria["produtos"]
    }
    origem = list(produtos_da_origem(fonte))
    retirados = set(cardapio["procedencia"]["retirada_bh"]["produtos"])
    assert len(origem) == 151
    assert len(produtos) == 119
    assert {texto(item["name"]) for item in origem} - set(produtos) == retirados
    for item in origem:
        if texto(item["name"]) in retirados:
            continue
        produto = produtos[texto(item["name"])]
        assert texto(produto["descricao"]) == texto(item.get("descript"))
        preco = item["price"] if "price" in item else item["options"][0]["price"]
        assert Decimal(produto["preco"]) == Decimal(preco) / 100
        assert bool(produto["chave_foto"]) == bool(item.get("avatarUrl"))
    assert produtos["Burrata da Casa"]["chave_foto"].endswith("-20260909.webp")


def test_bh_preserva_volume_ficha_e_restricoes_de_venda_da_origem():
    unidade = ler_cardapio_do_belo_cafe()["unidades"][0]
    produtos = {
        produto["nome"]: produto
        for categoria in unidade["categorias"]
        for produto in categoria["produtos"]
    }
    assert produtos["Cappuccino Cremoso"]["informacoes"]["volume"] == "200ml"
    vinho = produtos["Aresti Sauvignon Blanc"]["informacoes"]
    assert vinho["pais"] == "Chile"
    assert vinho["uvas"] == "Sauvignon Blanc"
    assert vinho["volume"] == "750ml"
    sem_venda = [p for p in produtos.values() if not p.get("venda_avulsa", True)]
    assert len(sem_venda) == 6
    assert produtos["Espumante Occasione brut"]["informacoes"]["observacao_venda"]
    assert not produtos["MIX DE QUINOA TROPICAL"]["venda_avulsa"]


@pytest.fixture
def unidade(db):
    return Unidade.objects.create(nome="Casa de teste", slug="casa-de-teste")


@pytest.mark.django_db
def test_correcao_de_nome_preserva_id_e_nao_altera_outra_unidade(unidade):
    semear_cardapio(cardapio_de(ESPRESSO))
    original = Produto.objetos.por_unidade(unidade).get()
    outra = Unidade.objects.create(nome="Outra", slug="outra")
    semear_cardapio(
        {"unidades": [{**cardapio_de(ESPRESSO)["unidades"][0], "slug": outra.slug}]}
    )
    resumos = semear_cardapio(
        cardapio_de(
            {
                **ESPRESSO,
                "nome": "Espresso corrigido",
                "nome_anterior": "Espresso",
            }
        )
    )
    original.refresh_from_db()
    assert original.nome == "Espresso corrigido"
    assert Produto.objetos.por_unidade(outra).get().nome == "Espresso"
    assert resumos[0].produtos_criados == resumos[0].produtos_removidos == 0
    repeticao = semear_cardapio(
        cardapio_de(
            {
                **ESPRESSO,
                "nome": "Espresso corrigido",
                "nome_anterior": "Espresso",
            }
        )
    )
    assert repeticao[0].produtos_atualizados == 0
    assert Produto.objetos.por_unidade(unidade).get().id == original.id


@pytest.mark.django_db
def test_componente_continua_visivel_mas_nao_pode_gerar_pedido(unidade):
    semear_cardapio(
        cardapio_de(
            {
                **ESPRESSO,
                "preco": "0.00",
                "venda_avulsa": False,
                "informacoes": {"observacao_venda": "Incluído no almoço executivo"},
            }
        )
    )
    produto = Produto.objetos.por_unidade(unidade).get()
    lista = Client().get(f"/api/unidades/{unidade.slug}/cardapio/").json()
    resumo = lista["categorias"][0]["produtos"][0]
    assert resumo["venda_avulsa"] is False
    assert resumo["preco_minimo"] is None
    detalhe = (
        Client().get(f"/api/unidades/{unidade.slug}/produtos/{produto.id}/").json()
    )
    assert detalhe["informacoes"]["observacao_venda"] == "Incluído no almoço executivo"
    with pytest.raises(ItemPedidoInvalido, match="avulsa"):
        criar_pedido(
            unidade=unidade,
            tipo_entrega=TipoEntrega.RETIRADA,
            cliente_nome="Cliente de teste",
            cliente_telefone="31999999999",
            itens=[ItemSolicitado(produto_id=produto.id, quantidade=1)],
        )


@pytest.mark.django_db
def test_preco_minimo_considera_somente_opcoes_ativas_e_grupos_obrigatorios(unidade):
    semear_cardapio(cardapio_de(BOWL))
    produto = Produto.objetos.por_unidade(unidade).get()
    Adicional.objetos.por_unidade(unidade).filter(nome="Frango grelhado").update(
        disponivel=False
    )
    lista = Client().get(f"/api/unidades/{unidade.slug}/cardapio/").json()
    detalhe = (
        Client().get(f"/api/unidades/{unidade.slug}/produtos/{produto.id}/").json()
    )
    assert lista["categorias"][0]["produtos"][0]["preco_minimo"] == "65.00"
    assert detalhe["preco_minimo"] == "65.00"
    assert detalhe["preco"] == "0.00"


@pytest.mark.django_db
def test_preco_minimo_soma_escolhas_obrigatorias_e_ignora_opcional(unidade):
    grupo = {
        "nome": "Escolha duas opções",
        "minimo_selecoes": 2,
        "maximo_selecoes": 2,
        "adicionais": [
            {"nome": "Primeira", "acrescimo_preco": "2.00"},
            {"nome": "Segunda", "acrescimo_preco": "3.00"},
            {"nome": "Terceira", "acrescimo_preco": "9.00"},
        ],
    }
    semear_cardapio(
        cardapio_de(
            {
                **BOWL,
                "preco": "10.00",
                "grupos_adicionais": [
                    grupo,
                    BOWL["grupos_adicionais"][0],
                    {**grupo, "nome": "Opcional", "minimo_selecoes": 0},
                ],
            }
        )
    )
    lista = Client().get(f"/api/unidades/{unidade.slug}/cardapio/").json()
    assert lista["categorias"][0]["produtos"][0]["preco_minimo"] == "69.00"
