from decimal import Decimal

import pytest
from django.test import Client

from cardapio.models import Categoria
from cardapio.servicos import criar_adicional, criar_grupo_adicional, criar_produto
from unidades.models import Unidade


@pytest.mark.django_db
def test_cardapio_oferece_opcoes_atuais_para_conferir_carrinho(
    django_assert_num_queries,
):
    unidade = Unidade.objects.create(nome="Casa BH", slug="bh-opcoes")
    categoria = Categoria.objetos.por_unidade(unidade).create(
        unidade=unidade, nome="Cafés"
    )
    produto = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Café",
        descricao="",
        preco=Decimal("10.00"),
    )
    grupo = criar_grupo_adicional(
        unidade=unidade,
        produto=produto,
        nome="Leite",
        minimo_selecoes=1,
        maximo_selecoes=1,
    )
    adicional = criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Vegetal",
        acrescimo_preco=Decimal("3.00"),
    )
    criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Indisponível",
        acrescimo_preco=Decimal("2.00"),
        disponivel=False,
    )
    caminho = f"/api/unidades/{unidade.slug}/cardapio/"
    compacto = Client().get(caminho).json()["categorias"][0]["produtos"][0]
    assert "grupos_adicionais" not in compacto

    with django_assert_num_queries(5):
        resposta = Client().get(caminho, {"incluir_opcoes": "1"})

    assert resposta.status_code == 200
    publicado = resposta.json()["categorias"][0]["produtos"][0]
    assert publicado["grupos_adicionais"] == [
        {
            "id": grupo.id,
            "nome": "Leite",
            "minimo_selecoes": 1,
            "maximo_selecoes": 1,
            "adicionais": [
                {"id": adicional.id, "nome": "Vegetal", "acrescimo_preco": "3.00"}
            ],
        }
    ]


@pytest.mark.django_db
def test_cardapio_publico_lista_somente_itens_visiveis_da_unidade() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp")
    categoria_bh = Categoria.objetos.sem_escopo().create(
        unidade=unidade_bh,
        nome="Cafés",
        ordem=2,
    )
    categoria_vazia = Categoria.objetos.sem_escopo().create(
        unidade=unidade_bh,
        nome="Sem produtos",
        ordem=1,
    )
    categoria_inativa = Categoria.objetos.sem_escopo().create(
        unidade=unidade_bh,
        nome="Oculta",
        ativo=False,
    )
    categoria_sp = Categoria.objetos.sem_escopo().create(
        unidade=unidade_sp,
        nome="Cafés",
    )
    espresso = criar_produto(
        unidade=unidade_bh,
        categoria=categoria_bh,
        nome="Espresso",
        descricao="Café espresso.",
        preco=Decimal("8.50"),
        ordem=1,
        chave_foto="cardapio/espresso.webp",
    )
    coado = criar_produto(
        unidade=unidade_bh,
        categoria=categoria_bh,
        nome="Coado",
        descricao="Café coado na hora.",
        preco=Decimal("9.00"),
        ordem=2,
    )
    criar_produto(
        unidade=unidade_bh,
        categoria=categoria_bh,
        nome="Indisponível",
        descricao="",
        preco=Decimal("10.00"),
        disponivel=False,
    )
    criar_produto(
        unidade=unidade_bh,
        categoria=categoria_inativa,
        nome="Produto oculto",
        descricao="",
        preco=Decimal("10.00"),
    )
    criar_produto(
        unidade=unidade_sp,
        categoria=categoria_sp,
        nome="Produto de SP",
        descricao="",
        preco=Decimal("11.00"),
    )

    resposta = Client().get("/api/unidades/bh/cardapio/")

    assert resposta.status_code == 200
    assert resposta.json() == {
        "unidade": {"nome": "Belô Café BH", "slug": "bh"},
        "categorias": [
            {
                "id": categoria_bh.id,
                "nome": "Cafés",
                "ordem": 2,
                "produtos": [
                    {
                        "id": espresso.id,
                        "nome": "Espresso",
                        "descricao": "Café espresso.",
                        "preco": "8.50",
                        "preco_minimo": "8.50",
                        "venda_avulsa": True,
                        "informacoes": {},
                        "chave_foto": "cardapio/espresso.webp",
                        "ordem": 1,
                    },
                    {
                        "id": coado.id,
                        "nome": "Coado",
                        "descricao": "Café coado na hora.",
                        "preco": "9.00",
                        "preco_minimo": "9.00",
                        "venda_avulsa": True,
                        "informacoes": {},
                        "chave_foto": "",
                        "ordem": 2,
                    },
                ],
            }
        ],
    }
    assert categoria_vazia.id not in {
        categoria["id"] for categoria in resposta.json()["categorias"]
    }


@pytest.mark.django_db
@pytest.mark.parametrize("slug", ["inexistente", "inativa"])
def test_cardapio_publico_nao_revela_unidade_inexistente_ou_inativa(slug: str) -> None:
    Unidade.objects.create(nome="Belô Café Inativa", slug="inativa", ativo=False)

    resposta = Client().get(f"/api/unidades/{slug}/cardapio/")

    assert resposta.status_code == 404
    assert resposta.json() == {
        "erro": {
            "codigo": "NAO_ENCONTRADO",
            "mensagem": "Recurso não encontrado.",
        }
    }


@pytest.mark.django_db
def test_detalhe_publico_inclui_grupos_e_adicionais_disponiveis() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-detalhe")
    categoria = Categoria.objetos.sem_escopo().create(
        unidade=unidade,
        nome="Brunch",
    )
    produto = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Bowl",
        descricao="Bowl montado pelo cliente.",
        preco=Decimal("24.00"),
    )
    grupo = criar_grupo_adicional(
        unidade=unidade,
        produto=produto,
        nome="Escolha uma proteína",
        minimo_selecoes=1,
        maximo_selecoes=1,
    )
    frango = criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Frango",
        acrescimo_preco=Decimal("8.00"),
    )
    criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Opção temporariamente indisponível",
        acrescimo_preco=Decimal("10.00"),
        disponivel=False,
    )

    resposta = Client().get(f"/api/unidades/{unidade.slug}/produtos/{produto.id}/")

    assert resposta.status_code == 200
    assert resposta.json() == {
        "id": produto.id,
        "nome": "Bowl",
        "descricao": "Bowl montado pelo cliente.",
        "preco": "24.00",
        "preco_minimo": "32.00",
        "venda_avulsa": True,
        "informacoes": {},
        "chave_foto": "",
        "categoria": {"id": categoria.id, "nome": "Brunch"},
        "grupos_adicionais": [
            {
                "id": grupo.id,
                "nome": "Escolha uma proteína",
                "minimo_selecoes": 1,
                "maximo_selecoes": 1,
                "adicionais": [
                    {
                        "id": frango.id,
                        "nome": "Frango",
                        "acrescimo_preco": "8.00",
                    }
                ],
            }
        ],
    }


@pytest.mark.django_db
def test_produto_com_grupo_obrigatorio_sem_opcoes_suficientes_nao_e_publicado() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-incompleto")
    categoria = Categoria.objetos.sem_escopo().create(
        unidade=unidade,
        nome="Bowls",
    )
    produto = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Bowl incompleto",
        descricao="",
        preco=Decimal("20.00"),
    )
    grupo = criar_grupo_adicional(
        unidade=unidade,
        produto=produto,
        nome="Escolha duas opções",
        minimo_selecoes=2,
        maximo_selecoes=2,
    )
    criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Única opção disponível",
        acrescimo_preco=Decimal("0.00"),
    )
    criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Opção indisponível",
        acrescimo_preco=Decimal("0.00"),
        disponivel=False,
    )

    resposta_cardapio = Client().get(f"/api/unidades/{unidade.slug}/cardapio/")
    resposta_produto = Client().get(
        f"/api/unidades/{unidade.slug}/produtos/{produto.id}/"
    )

    assert resposta_cardapio.status_code == 200
    assert resposta_cardapio.json()["categorias"] == []
    assert resposta_produto.status_code == 404


@pytest.mark.django_db
def test_detalhe_omite_grupo_opcional_sem_adicionais_disponiveis() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-grupo-vazio")
    categoria = Categoria.objetos.sem_escopo().create(
        unidade=unidade,
        nome="Cafés",
    )
    produto = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Café",
        descricao="",
        preco=Decimal("9.00"),
    )
    grupo = criar_grupo_adicional(
        unidade=unidade,
        produto=produto,
        nome="Complementos",
        minimo_selecoes=0,
        maximo_selecoes=1,
    )
    criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Canela",
        acrescimo_preco=Decimal("0.00"),
        disponivel=False,
    )

    resposta = Client().get(f"/api/unidades/{unidade.slug}/produtos/{produto.id}/")

    assert resposta.status_code == 200
    assert resposta.json()["grupos_adicionais"] == []


@pytest.mark.django_db
def test_detalhe_mostra_adicional_sem_preco_sem_oferecer_compra() -> None:
    unidade = Unidade.objects.create(nome="Casa BH", slug="bh-preco-pendente")
    categoria = Categoria.objetos.por_unidade(unidade).create(
        unidade=unidade, nome="Brunch"
    )
    produto = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Açaí",
        descricao="",
        preco=Decimal("34.00"),
    )
    grupo = criar_grupo_adicional(
        unidade=unidade,
        produto=produto,
        nome="Adicionais",
        minimo_selecoes=0,
        maximo_selecoes=2,
    )
    adicional = criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Paçoca",
        acrescimo_preco=Decimal("0.00"),
        disponivel=False,
    )
    adicional.exige_preco = True
    adicional.save()

    cliente = Client()
    rota = f"/api/unidades/{unidade.slug}/produtos/{produto.id}/"
    assert cliente.get(rota).json()["grupos_adicionais"] == []
    assert cliente.get(rota).json().get("grupos_com_preco_pendente", []) == [
        {
            "id": grupo.id,
            "nome": grupo.nome,
            "adicionais": [{"id": adicional.id, "nome": adicional.nome}],
        }
    ]

    adicional.disponivel = True
    adicional.save()
    assert cliente.get(rota).json()["grupos_adicionais"] == []

    adicional.acrescimo_preco = Decimal("3.50")
    adicional.save()
    atualizado = cliente.get(rota).json()
    assert atualizado.get("grupos_com_preco_pendente", []) == []
    assert atualizado["grupos_adicionais"][0]["adicionais"] == [
        {"id": adicional.id, "nome": adicional.nome, "acrescimo_preco": "3.50"}
    ]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "estado",
    ["outra_unidade", "categoria_inativa", "inativo", "indisponivel"],
)
def test_detalhe_publico_nao_revela_produto_fora_do_cardapio_visivel(
    estado: str,
) -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh-segura")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp-segura")
    categoria_bh = Categoria.objetos.sem_escopo().create(
        unidade=unidade_bh,
        nome="Cafés",
    )
    categoria_sp = Categoria.objetos.sem_escopo().create(
        unidade=unidade_sp,
        nome="Cafés",
    )
    configuracao = {
        "outra_unidade": (unidade_sp, categoria_sp, True, True),
        "categoria_inativa": (unidade_bh, categoria_bh, True, True),
        "inativo": (unidade_bh, categoria_bh, False, True),
        "indisponivel": (unidade_bh, categoria_bh, True, False),
    }
    unidade_produto, categoria, ativo, disponivel = configuracao[estado]
    if estado == "categoria_inativa":
        categoria.ativo = False
        categoria.save(update_fields=["ativo"])
    produto = criar_produto(
        unidade=unidade_produto,
        categoria=categoria,
        nome=f"Produto {estado}",
        descricao="",
        preco=Decimal("10.00"),
        ativo=ativo,
        disponivel=disponivel,
    )

    resposta = Client().get(f"/api/unidades/{unidade_bh.slug}/produtos/{produto.id}/")

    assert resposta.status_code == 404
    assert resposta.json()["erro"]["codigo"] == "NAO_ENCONTRADO"
