import json
from decimal import Decimal

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client

from cardapio.models import Categoria
from cardapio.servicos import criar_adicional, criar_grupo_adicional, criar_produto
from unidades.models import (
    PapelUsuarioUnidade,
    Unidade,
    VinculoUsuarioUnidade,
)

ROTA_CSRF = "/api/autenticacao/csrf/"
SENHA_TESTE = "senha-segura-exclusiva-dos-testes"


def _rota(unidade: Unidade, recurso: str, recurso_id: int | None = None) -> str:
    base = f"/api/administracao/unidades/{unidade.slug}/{recurso}/"
    return f"{base}{recurso_id}/" if recurso_id is not None else base


def _criar_operador(
    unidade: Unidade,
    papel: str = PapelUsuarioUnidade.GERENTE_UNIDADE,
):
    usuario = get_user_model().objects.create_user(
        username=f"operador-cardapio-{VinculoUsuarioUnidade.objects.count()}",
        password=SENHA_TESTE,
    )
    VinculoUsuarioUnidade.objects.create(
        usuario=usuario,
        unidade=unidade,
        papel=papel,
    )
    return usuario


def _cliente_autenticado(usuario) -> Client:
    cliente = Client(enforce_csrf_checks=True)
    cliente.force_login(usuario)
    return cliente


def _obter_token_csrf(cliente: Client) -> str:
    resposta = cliente.get(ROTA_CSRF)
    assert resposta.status_code == 200
    return cliente.cookies[settings.CSRF_COOKIE_NAME].value


def _requisicao_json(
    cliente: Client,
    metodo: str,
    rota: str,
    payload: dict,
    token_csrf: str,
):
    return getattr(cliente, metodo)(
        rota,
        data=json.dumps(payload),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_csrf,
    )


def _criar_cardapio(unidade: Unidade):
    categoria = Categoria.objetos.sem_escopo().create(
        unidade=unidade,
        nome="Cafés",
        ordem=2,
    )
    produto = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Espresso",
        descricao="Café curto.",
        preco=Decimal("8.50"),
        ordem=1,
    )
    grupo = criar_grupo_adicional(
        unidade=unidade,
        produto=produto,
        nome="Complementos",
        minimo_selecoes=0,
        maximo_selecoes=2,
    )
    adicional = criar_adicional(
        unidade=unidade,
        grupo=grupo,
        nome="Canela",
        acrescimo_preco=Decimal("0.00"),
    )
    return categoria, produto, grupo, adicional


@pytest.mark.django_db
def test_cardapio_administrativo_exige_gestor_da_unidade() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-acesso-cardapio")
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)

    resposta_sem_sessao = Client().get(_rota(unidade, "cardapio"))
    resposta_atendente = _cliente_autenticado(atendente).get(_rota(unidade, "cardapio"))

    assert resposta_sem_sessao.status_code == 401
    assert resposta_sem_sessao.json()["erro"]["codigo"] == "NAO_AUTENTICADO"
    assert resposta_atendente.status_code == 403
    assert resposta_atendente.json()["erro"]["codigo"] == "SEM_PERMISSAO"


@pytest.mark.django_db
def test_cardapio_administrativo_lista_todos_os_estados_sem_misturar_unidades() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh-lista-admin")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp-lista-admin")
    categoria, produto, grupo, adicional = _criar_cardapio(unidade_bh)
    categoria.ativo = False
    categoria.save(update_fields=["ativo"])
    produto.disponivel = False
    produto.save(update_fields=["disponivel"])
    adicional.disponivel = False
    adicional.save(update_fields=["disponivel"])
    _criar_cardapio(unidade_sp)
    gerente = _criar_operador(unidade_bh)

    resposta = _cliente_autenticado(gerente).get(_rota(unidade_bh, "cardapio"))

    assert resposta.status_code == 200
    assert "no-store" in resposta["Cache-Control"]
    assert resposta.json() == {
        "unidade": {
            "id": unidade_bh.id,
            "nome": "Belô Café BH",
            "slug": "bh-lista-admin",
        },
        "categorias": [
            {
                "id": categoria.id,
                "nome": "Cafés",
                "ordem": 2,
                "ativo": False,
                "produtos": [
                    {
                        "id": produto.id,
                        "categoria_id": categoria.id,
                        "nome": "Espresso",
                        "descricao": "Café curto.",
                        "preco": "8.50",
                        "chave_foto": "",
                        "ordem": 1,
                        "ativo": True,
                        "disponivel": False,
                        "grupos_adicionais": [
                            {
                                "id": grupo.id,
                                "produto_id": produto.id,
                                "nome": "Complementos",
                                "minimo_selecoes": 0,
                                "maximo_selecoes": 2,
                                "adicionais": [
                                    {
                                        "id": adicional.id,
                                        "grupo_id": grupo.id,
                                        "nome": "Canela",
                                        "acrescimo_preco": "0.00",
                                        "disponivel": False,
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
    }


@pytest.mark.django_db
def test_gestor_cria_cardapio_completo_e_relacoes_respeitam_a_unidade() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh-criacao")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp-criacao")
    categoria_sp, *_ = _criar_cardapio(unidade_sp)
    gestor = _criar_operador(unidade_bh)
    cliente = _cliente_autenticado(gestor)
    token_csrf = _obter_token_csrf(cliente)

    resposta_categoria = _requisicao_json(
        cliente,
        "post",
        _rota(unidade_bh, "categorias"),
        {"nome": "Brunch", "ordem": 3, "ativo": True},
        token_csrf,
    )
    categoria_id = resposta_categoria.json()["id"]
    resposta_produto = _requisicao_json(
        cliente,
        "post",
        _rota(unidade_bh, "produtos"),
        {
            "categoria_id": categoria_id,
            "nome": "Bowl",
            "descricao": "Bowl montado.",
            "preco": "24.00",
            "chave_foto": "",
            "ordem": 1,
            "ativo": True,
            "disponivel": True,
        },
        token_csrf,
    )
    produto_id = resposta_produto.json()["id"]
    resposta_grupo = _requisicao_json(
        cliente,
        "post",
        _rota(unidade_bh, "grupos-adicionais"),
        {
            "produto_id": produto_id,
            "nome": "Escolha uma proteína",
            "minimo_selecoes": 1,
            "maximo_selecoes": 1,
        },
        token_csrf,
    )
    grupo_id = resposta_grupo.json()["id"]
    resposta_adicional = _requisicao_json(
        cliente,
        "post",
        _rota(unidade_bh, "adicionais"),
        {
            "grupo_id": grupo_id,
            "nome": "Frango",
            "acrescimo_preco": "8.00",
            "disponivel": True,
        },
        token_csrf,
    )
    resposta_outra_unidade = _requisicao_json(
        cliente,
        "post",
        _rota(unidade_bh, "produtos"),
        {
            "categoria_id": categoria_sp.id,
            "nome": "Produto indevido",
            "descricao": "",
            "preco": "10.00",
        },
        token_csrf,
    )

    assert resposta_categoria.status_code == 201
    assert resposta_produto.status_code == 201
    assert resposta_grupo.status_code == 201
    assert resposta_adicional.status_code == 201
    assert resposta_adicional.json()["grupo_id"] == grupo_id
    assert resposta_outra_unidade.status_code == 404
    assert resposta_outra_unidade.json()["erro"]["codigo"] == "NAO_ENCONTRADO"


@pytest.mark.django_db
def test_gestor_consulta_listas_e_detalhes_de_cada_recurso() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-consultas")
    categoria, produto, grupo, adicional = _criar_cardapio(unidade)
    gestor = _criar_operador(unidade)
    cliente = _cliente_autenticado(gestor)
    recursos = [
        ("categorias", categoria),
        ("produtos", produto),
        ("grupos-adicionais", grupo),
        ("adicionais", adicional),
    ]

    for nome_rota, recurso in recursos:
        resposta_lista = cliente.get(_rota(unidade, nome_rota))
        resposta_detalhe = cliente.get(_rota(unidade, nome_rota, recurso.id))

        assert resposta_lista.status_code == 200
        assert [item["id"] for item in resposta_lista.json()] == [recurso.id]
        assert resposta_detalhe.status_code == 200
        assert resposta_detalhe.json()["id"] == recurso.id
        assert "no-store" in resposta_lista["Cache-Control"]
        assert "no-store" in resposta_detalhe["Cache-Control"]


@pytest.mark.django_db
def test_patch_parcial_edita_recursos_e_alterna_disponibilidade_em_um_clique() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-edicao")
    categoria, produto, grupo, adicional = _criar_cardapio(unidade)
    gestor = _criar_operador(unidade, PapelUsuarioUnidade.ADMIN_GERAL)
    cliente = _cliente_autenticado(gestor)
    token_csrf = _obter_token_csrf(cliente)

    respostas = [
        _requisicao_json(
            cliente,
            "patch",
            _rota(unidade, "categorias", categoria.id),
            {"ordem": 5, "ativo": False},
            token_csrf,
        ),
        _requisicao_json(
            cliente,
            "patch",
            _rota(unidade, "produtos", produto.id),
            {"preco": "9.50", "disponivel": False},
            token_csrf,
        ),
        _requisicao_json(
            cliente,
            "patch",
            _rota(unidade, "grupos-adicionais", grupo.id),
            {"minimo_selecoes": 1, "maximo_selecoes": 2},
            token_csrf,
        ),
        _requisicao_json(
            cliente,
            "patch",
            _rota(unidade, "adicionais", adicional.id),
            {"disponivel": False},
            token_csrf,
        ),
    ]

    assert [resposta.status_code for resposta in respostas] == [200, 200, 200, 200]
    assert respostas[1].json()["disponivel"] is False
    assert respostas[3].json()["disponivel"] is False
    produto.refresh_from_db()
    adicional.refresh_from_db()
    assert produto.preco == Decimal("9.50")
    assert not produto.disponivel
    assert not adicional.disponivel


@pytest.mark.django_db
def test_mutacoes_exigem_csrf_e_limites_de_grupo_coerentes() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-validacao")
    _categoria, _produto, grupo, _adicional = _criar_cardapio(unidade)
    gestor = _criar_operador(unidade)
    cliente = _cliente_autenticado(gestor)
    rota_grupo = _rota(unidade, "grupos-adicionais", grupo.id)

    resposta_sem_csrf = cliente.patch(
        rota_grupo,
        data=json.dumps({"minimo_selecoes": 3, "maximo_selecoes": 2}),
        content_type="application/json",
    )
    token_csrf = _obter_token_csrf(cliente)
    resposta_invalida = _requisicao_json(
        cliente,
        "patch",
        rota_grupo,
        {"minimo_selecoes": 3, "maximo_selecoes": 2},
        token_csrf,
    )

    assert resposta_sem_csrf.status_code == 403
    assert resposta_sem_csrf.json()["erro"]["codigo"] == "CSRF_INVALIDO"
    assert resposta_invalida.status_code == 400
    assert resposta_invalida.json()["erro"]["codigo"] == "VALIDACAO"
    assert "maximo_selecoes" in resposta_invalida.json()["erro"]["campos"]
    grupo.refresh_from_db()
    assert grupo.minimo_selecoes == 0
    assert grupo.maximo_selecoes == 2


@pytest.mark.django_db
def test_delete_remove_folhas_e_recusa_categoria_em_uso() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-remocao")
    categoria, produto, grupo, adicional = _criar_cardapio(unidade)
    gestor = _criar_operador(unidade)
    cliente = _cliente_autenticado(gestor)
    token_csrf = _obter_token_csrf(cliente)

    resposta_categoria_em_uso = cliente.delete(
        _rota(unidade, "categorias", categoria.id),
        HTTP_X_CSRFTOKEN=token_csrf,
    )
    respostas = [
        cliente.delete(
            _rota(unidade, "adicionais", adicional.id),
            HTTP_X_CSRFTOKEN=token_csrf,
        ),
        cliente.delete(
            _rota(unidade, "grupos-adicionais", grupo.id),
            HTTP_X_CSRFTOKEN=token_csrf,
        ),
        cliente.delete(
            _rota(unidade, "produtos", produto.id),
            HTTP_X_CSRFTOKEN=token_csrf,
        ),
        cliente.delete(
            _rota(unidade, "categorias", categoria.id),
            HTTP_X_CSRFTOKEN=token_csrf,
        ),
    ]

    assert resposta_categoria_em_uso.status_code == 409
    assert resposta_categoria_em_uso.json()["erro"]["codigo"] == "RECURSO_EM_USO"
    assert [resposta.status_code for resposta in respostas] == [204, 204, 204, 204]
    assert not Categoria.objetos.por_unidade(unidade).exists()
