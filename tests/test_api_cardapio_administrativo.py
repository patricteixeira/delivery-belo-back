import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client

from cardapio.models import Categoria, Produto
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
def test_equipe_cria_modelo_de_adicionais_e_replica_em_lote():
    unidade = Unidade.objects.create(nome="Belô BH", slug="bh-modelos")
    categoria, primeiro, _, _ = _criar_cardapio(unidade)
    segundo = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Açaí Belô",
        descricao="",
        preco=Decimal("38.00"),
    )
    outro = Unidade.objects.create(nome="Belô SP", slug="sp-modelos")
    _, produto_externo, _, _ = _criar_cardapio(outro)
    cliente = _cliente_autenticado(_criar_operador(unidade))
    token = _obter_token_csrf(cliente)
    modelo = _requisicao_json(
        cliente,
        "post",
        _rota(unidade, "grupos-adicionais"),
        {
            "produto_id": None,
            "nome": "Deseja talheres?",
            "maximo_selecoes": 1,
        },
        token,
    )
    assert modelo.status_code == 201
    rota_modelo = _rota(unidade, "grupos-adicionais", modelo.json()["id"])
    opcao = _requisicao_json(
        cliente,
        "post",
        _rota(unidade, "adicionais"),
        {
            "grupo_id": modelo.json()["id"],
            "nome": "Sim",
            "acrescimo_preco": "0.00",
        },
        token,
    )
    assert opcao.status_code == 201
    invalido = _requisicao_json(
        cliente,
        "post",
        rota_modelo + "replicar/",
        {
            "produtos_ids": [primeiro.id, produto_externo.id],
        },
        token,
    )
    assert invalido.status_code == 404
    for quantidade in (2, 0):
        replica = _requisicao_json(
            cliente,
            "post",
            rota_modelo + "replicar/",
            {
                "produtos_ids": [primeiro.id, segundo.id],
            },
            token,
        )
        assert replica.status_code == 200
        assert replica.json()["criados"] == quantidade
    for produto in (primeiro, segundo):
        resposta = cliente.get(f"/api/unidades/{unidade.slug}/produtos/{produto.id}/")
        talheres = next(
            grupo
            for grupo in resposta.json()["grupos_adicionais"]
            if grupo["nome"] == "Deseja talheres?"
        )
        assert talheres["minimo_selecoes"] == 0
        assert talheres["adicionais"][0]["nome"] == "Sim"
        assert talheres["adicionais"][0]["id"] != opcao.json()["id"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "alteracao", ["autorrelacao", "mover_para_combo", "converter_em_combo"]
)
def test_rejeita_edicao_que_invalidaria_produtos_do_grupo(alteracao):
    unidade = Unidade.objects.create(nome="Belô BH", slug="bh-vinculos")
    categoria, espresso, grupo, _ = _criar_cardapio(unidade)
    coado = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Coado",
        descricao="",
        preco=Decimal("9.00"),
    )
    combo = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Combo",
        descricao="",
        preco=Decimal("15.00"),
        eh_combo=True,
    )
    cliente = _cliente_autenticado(_criar_operador(unidade))
    token = _obter_token_csrf(cliente)
    resposta = _requisicao_json(
        cliente,
        "post",
        _rota(unidade, "adicionais"),
        {
            "grupo_id": grupo.id,
            "produto_componente_id": coado.id,
            "acrescimo_preco": "9.00",
        },
        token,
    )
    assert resposta.status_code == 201
    rota = _rota(unidade, "grupos-adicionais", grupo.id)
    if alteracao == "autorrelacao":
        dados = {"produto_id": coado.id}
    elif alteracao == "mover_para_combo":
        dados = {"produto_id": combo.id}
    else:
        rota = _rota(unidade, "produtos", espresso.id)
        dados = {"eh_combo": True}
    resposta = _requisicao_json(cliente, "patch", rota, dados, token)
    assert resposta.status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize("como_combo", [False, True])
@pytest.mark.parametrize("venda_avulsa", [False, True])
def test_equipe_duplica_produto_com_foto_e_grupos_em_outra_categoria(
    como_combo, venda_avulsa
):
    unidade = Unidade.objects.create(nome="Belô BH", slug="bh-copias")
    _, original, grupo, opcao = _criar_cardapio(unidade)
    destino = Categoria.objetos.por_unidade(unidade).create(
        unidade=unidade, nome="Promoções"
    )
    original.chave_foto = "cafes/espresso.webp"
    original.selos = ["Recomendação"]
    original.venda_avulsa = venda_avulsa
    original.save(update_fields=["chave_foto", "selos", "venda_avulsa"])
    cliente = _cliente_autenticado(_criar_operador(unidade))
    token = _obter_token_csrf(cliente)
    resposta = _requisicao_json(
        cliente,
        "post",
        f"{_rota(unidade, 'produtos', original.id)}duplicar/",
        {
            "categoria_id": destino.id,
            "nome": "Espresso da semana",
            "como_combo": como_combo,
        },
        token,
    )
    assert resposta.status_code == 201
    cardapio = cliente.get(_rota(unidade, "cardapio")).json()
    categoria = next(
        categoria
        for categoria in cardapio["categorias"]
        if categoria["id"] == destino.id
    )
    copia = categoria["produtos"][0]
    assert copia["id"] != original.id
    assert copia["nome"] == "Espresso da semana"
    assert copia["chave_foto"] == original.chave_foto
    assert copia["descricao"] == original.descricao
    assert copia["selos"] == original.selos
    assert copia["ativo"] is False
    assert copia.get("eh_combo", False) is como_combo
    registro = Produto.objetos.por_unidade(unidade).get(pk=copia["id"])
    assert registro.venda_avulsa is (como_combo or venda_avulsa)
    copiado = next(
        valor for valor in copia["grupos_adicionais"] if valor["nome"] == grupo.nome
    )
    assert copiado["id"] != grupo.id
    assert copiado["adicionais"][0]["nome"] == opcao.nome
    assert copiado["adicionais"][0]["id"] != opcao.id
    if como_combo:
        principal = next(
            valor
            for valor in copia["grupos_adicionais"]
            if valor["nome"] == "Item principal"
        )
        assert principal["minimo_selecoes"] == principal["maximo_selecoes"] == 1
        assert principal["adicionais"][0]["produto_componente_id"] == original.id
        bolo = criar_produto(
            unidade=unidade,
            categoria=destino,
            nome="Bolo",
            descricao="",
            preco=Decimal("12.00"),
        )
        alteracao = _requisicao_json(
            cliente,
            "patch",
            _rota(unidade, "produtos", copia["id"]),
            {"preco": "18.00", "produtos_combo_ids": [original.id, bolo.id]},
            token,
        )
        assert alteracao.status_code == 200
        cardapio_atual = cliente.get(_rota(unidade, "cardapio")).json()
        grupos = next(
            p["grupos_adicionais"]
            for categoria in cardapio_atual["categorias"]
            for p in categoria["produtos"]
            if p["id"] == copia["id"]
        )
        principal_atual = next(g for g in grupos if g["id"] == principal["id"])
        assert (
            principal_atual["minimo_selecoes"]
            == principal_atual["maximo_selecoes"]
            == 2
        )
        assert {a["produto_componente_id"] for a in principal_atual["adicionais"]} == {
            original.id,
            bolo.id,
        }
        assert any(g["id"] == copiado["id"] for g in grupos)


@pytest.mark.django_db
def test_combo_percentual_usa_precos_avulsos_dos_itens_escolhidos(monkeypatch):
    monkeypatch.setattr(
        "unidades.servicos.timezone.now", lambda: datetime(2026, 12, 7, 15, tzinfo=UTC)
    )
    unidade = Unidade.objects.create(
        nome="Belô BH",
        slug="bh-combo-percentual",
        horarios_funcionamento=[{"dia_semana": 0, "abre": "08:00", "fecha": "18:00"}],
    )
    categoria, espresso, _, _ = _criar_cardapio(unidade)
    coado = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Coado",
        descricao="",
        preco=Decimal("11.50"),
    )
    cliente = _cliente_autenticado(_criar_operador(unidade))
    token = _obter_token_csrf(cliente)
    combo = _requisicao_json(
        cliente,
        "post",
        _rota(unidade, "produtos"),
        {
            "categoria_id": categoria.id,
            "nome": "Cafés juntos",
            "preco": "0.00",
            "eh_combo": True,
            "percentual_desconto_combo": 30,
        },
        token,
    ).json()
    assert combo["percentual_desconto_combo"] == 30
    grupo = _requisicao_json(
        cliente,
        "post",
        _rota(unidade, "grupos-adicionais"),
        {
            "produto_id": combo["id"],
            "nome": "Cafés",
            "minimo_selecoes": 1,
            "maximo_selecoes": 2,
        },
        token,
    ).json()
    opcoes = [
        _requisicao_json(
            cliente,
            "post",
            _rota(unidade, "adicionais"),
            {"grupo_id": grupo["id"], "produto_componente_id": produto.id},
            token,
        ).json()["id"]
        for produto in (espresso, coado)
    ]
    publico = cliente.get(
        f"/api/unidades/{unidade.slug}/produtos/{combo['id']}/"
    ).json()
    assert publico["preco_minimo"] == "5.95"
    assert publico["grupos_adicionais"][0]["adicionais"][0]["preco_avulso"] in {
        "8.50",
        "11.50",
    }
    dados = {
        "slug_unidade": unidade.slug,
        "tipo_entrega": "retirada",
        "cliente_nome": "Cliente Teste",
        "cliente_telefone": "31999990000",
        "itens": [{"produto_id": combo["id"], "adicionais_ids": opcoes}],
        "total_conferido": "14.00",
    }
    checkout = _requisicao_json(cliente, "post", "/api/pedidos/", dados, token)
    assert checkout.status_code == 201
    assert checkout.json()["total"] == "14.00"


@pytest.mark.django_db
def test_monta_combo_em_uma_etapa_com_itens_fixos_de_categorias_distintas():
    unidade = Unidade.objects.create(nome="Belô", slug="bh")
    categoria, espresso, _, _ = _criar_cardapio(unidade)
    lanches = Categoria.objetos.sem_escopo().create(unidade=unidade, nome="Lanches")
    pao = criar_produto(
        unidade=unidade,
        categoria=lanches,
        nome="Pão de queijo",
        descricao="",
        preco=Decimal("6.50"),
    )
    pao.chave_foto = "lanches/pao.webp"
    pao.save(update_fields=["chave_foto"])
    espresso.chave_foto = "cafes/espresso.webp"
    espresso.save(update_fields=["chave_foto"])
    cliente = _cliente_autenticado(_criar_operador(unidade))
    resposta = _requisicao_json(
        cliente,
        "post",
        _rota(unidade, "produtos"),
        {
            "nome": "Café da manhã",
            "categoria_id": categoria.id,
            "eh_combo": True,
            "preco": "0.00",
            "percentual_desconto_combo": 20,
            "produtos_combo_ids": [pao.id, espresso.id],
        },
        _obter_token_csrf(cliente),
    )
    assert resposta.status_code == 201
    categorias = cliente.get(_rota(unidade, "cardapio")).json()["categorias"]
    combo = next(
        p for c in categorias for p in c["produtos"] if p["id"] == resposta.json()["id"]
    )
    (grupo,) = combo["grupos_adicionais"]
    assert grupo["minimo_selecoes"] == grupo["maximo_selecoes"] == 2
    assert {a["produto_componente_id"] for a in grupo["adicionais"]} == {
        pao.id,
        espresso.id,
    }
    assert all(a["acrescimo_preco"] == "0.00" for a in grupo["adicionais"])
    publico = cliente.get(f"/api/unidades/{unidade.slug}/cardapio/").json()
    combo_publico = next(
        p
        for c in publico["categorias"]
        for p in c["produtos"]
        if p["id"] == combo["id"]
    )
    assert {i["nome"]: i["chave_foto"] for i in combo_publico["itens_combo"]} == {
        "Pão de queijo": "lanches/pao.webp",
        "Espresso": "cafes/espresso.webp",
    }
    espresso_preservado = next(
        a for a in grupo["adicionais"] if a["produto_componente_id"] == espresso.id
    )
    resposta = _requisicao_json(
        cliente,
        "patch",
        _rota(unidade, "produtos", combo["id"]),
        {
            "preco": "7.50",
            "percentual_desconto_combo": None,
            "produtos_combo_ids": [espresso.id],
        },
        _obter_token_csrf(cliente),
    )
    assert resposta.status_code == 200
    detalhe = cliente.get(
        f"/api/unidades/{unidade.slug}/produtos/{combo['id']}/"
    ).json()
    assert detalhe["preco"] == "7.50"
    (grupo_publico,) = detalhe["grupos_adicionais"]
    assert grupo_publico["minimo_selecoes"] == grupo_publico["maximo_selecoes"] == 1
    assert [a["id"] for a in grupo_publico["adicionais"]] == [espresso_preservado["id"]]

    exclusao = cliente.delete(
        _rota(unidade, "produtos", combo["id"]),
        HTTP_X_CSRFTOKEN=_obter_token_csrf(cliente),
    )
    assert exclusao.status_code == 204
    assert (
        cliente.get(f"/api/unidades/{unidade.slug}/produtos/{combo['id']}/").status_code
        == 404
    )


@pytest.mark.django_db
def test_recusa_itens_invalidos_sem_salvar_combo_parcial():
    unidade = Unidade.objects.create(nome="Belô", slug="bh")
    categoria, espresso, _, _ = _criar_cardapio(unidade)
    outra = Unidade.objects.create(nome="Outra", slug="sp")
    _, externo, _, _ = _criar_cardapio(outra)
    outro_combo = criar_produto(
        unidade=unidade,
        categoria=categoria,
        nome="Outro",
        descricao="",
        preco=Decimal("9.00"),
        eh_combo=True,
    )
    cliente = _cliente_autenticado(_criar_operador(unidade))
    token = _obter_token_csrf(cliente)
    for item in [externo, espresso, outro_combo]:
        resposta = _requisicao_json(
            cliente,
            "post",
            _rota(unidade, "produtos"),
            {
                "nome": "Inválido",
                "categoria_id": categoria.id,
                "eh_combo": True,
                "preco": "10.00",
                "produtos_combo_ids": [espresso.id, item.id],
            },
            token,
        )
        assert resposta.status_code == 400
        assert not Produto.objetos.por_unidade(unidade).filter(nome="Inválido").exists()


@pytest.mark.django_db
def test_equipe_monta_combo_com_produtos_e_preco_total(monkeypatch):
    monkeypatch.setattr(
        "unidades.servicos.timezone.now", lambda: datetime(2026, 12, 7, 15, tzinfo=UTC)
    )
    unidade = Unidade.objects.create(
        nome="Belô BH",
        slug="bh-combos",
        horarios_funcionamento=[{"dia_semana": 0, "abre": "08:00", "fecha": "18:00"}],
    )
    categoria, espresso, _, _ = _criar_cardapio(unidade)
    espresso.chave_foto = "cafes/espresso.webp"
    espresso.save(update_fields=["chave_foto"])
    cliente = _cliente_autenticado(_criar_operador(unidade))
    token = _obter_token_csrf(cliente)
    combo = _requisicao_json(
        cliente,
        "post",
        _rota(unidade, "produtos"),
        {
            "categoria_id": categoria.id,
            "nome": "Combo da semana",
            "preco": "20.00",
            "eh_combo": True,
        },
        token,
    )
    assert combo.status_code == 201
    combo_id = combo.json()["id"]
    rota_publica = f"/api/unidades/{unidade.slug}/produtos/{combo_id}/"
    assert cliente.get(rota_publica).status_code == 404
    grupo = _requisicao_json(
        cliente,
        "post",
        _rota(unidade, "grupos-adicionais"),
        {
            "produto_id": combo_id,
            "nome": "Bebida",
            "minimo_selecoes": 1,
            "maximo_selecoes": 1,
        },
        token,
    )
    assert grupo.status_code == 201
    opcao = _requisicao_json(
        cliente,
        "post",
        _rota(unidade, "adicionais"),
        {
            "grupo_id": grupo.json()["id"],
            "produto_componente_id": espresso.id,
        },
        token,
    )
    assert opcao.status_code == 201
    publico = cliente.get(rota_publica)
    assert publico.json()["eh_combo"] is True
    item_combo = publico.json()["grupos_adicionais"][0]["adicionais"][0]
    assert item_combo["nome"] == "Espresso"
    assert item_combo["chave_foto"] == "cafes/espresso.webp"

    espresso.chave_foto = "cafes/espresso-novo.webp"
    espresso.save(update_fields=["chave_foto"])
    grupos_atualizados = cliente.get(rota_publica).json()["grupos_adicionais"]
    item_combo = grupos_atualizados[0]["adicionais"][0]
    assert item_combo["chave_foto"] == "cafes/espresso-novo.webp"
    dados = {
        "slug_unidade": unidade.slug,
        "tipo_entrega": "retirada",
        "cliente_nome": "Cliente Teste",
        "cliente_telefone": "31900000001",
        "itens": [{"produto_id": combo_id, "adicionais_ids": [opcao.json()["id"]]}],
    }
    checkout = _requisicao_json(cliente, "post", "/api/pedidos/", dados, token)
    assert checkout.status_code == 201
    assert checkout.json()["total"] == "20.00"
    espresso.disponivel = False
    espresso.save(update_fields=["disponivel"])
    assert cliente.get(rota_publica).status_code == 404
    assert (
        _requisicao_json(cliente, "post", "/api/pedidos/", dados, token).status_code
        == 400
    )


@pytest.mark.django_db
def test_produto_publica_selos_e_preco_promocional_so_no_horario(monkeypatch):
    agora = datetime(2026, 12, 7, 15, tzinfo=UTC)
    monkeypatch.setattr("unidades.servicos.timezone.now", lambda: agora)
    unidade = Unidade.objects.create(nome="Belô BH", slug="bh-promocao")
    _, produto, _, _ = _criar_cardapio(unidade)
    cliente = _cliente_autenticado(_criar_operador(unidade))
    token = _obter_token_csrf(cliente)
    intervalo = {"dia_semana": 0, "abre": "11:00", "fecha": "13:00"}
    resposta = _requisicao_json(
        cliente,
        "patch",
        _rota(unidade, "produtos", produto.id),
        {
            "selos": ["Recomendação"],
            "preco_promocional": "7.50",
            "horarios_promocao": [intervalo],
            "horarios_disponibilidade": [
                {"dia_semana": 0, "abre": "08:00", "fecha": "18:00"}
            ],
        },
        token,
    )
    assert resposta.status_code == 200
    rota = f"/api/unidades/{unidade.slug}/produtos/{produto.id}/"
    corpo = cliente.get(rota).json()
    assert corpo["selos"] == ["Recomendação"]
    assert corpo["preco"] == "7.50"
    assert corpo["preco_regular"] == "8.50"
    agora = agora.replace(hour=16)
    assert cliente.get(rota).json()["preco"] == "8.50"
    agora = agora.replace(hour=21)
    assert cliente.get(rota).status_code == 404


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
