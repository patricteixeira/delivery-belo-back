import pytest

from cardapio.models import Categoria
from cardapio.semeadura import ler_cardapio_do_belo_cafe, semear_cardapio
from pedidos.models import EstadoPedido
from pedidos.servicos import PermissaoOperacionalNegada, transicionar_pedido
from tests.test_api_cardapio_administrativo import (
    _cliente_autenticado,
    _criar_cardapio,
    _criar_operador,
    _obter_token_csrf,
    _requisicao_json,
)
from tests.test_transicoes_pedido import _criar_pedido
from unidades.models import PapelUsuarioUnidade, Unidade


def test_categorias_retiradas_do_delivery_bh_ficam_ocultas_no_dado_versionado():
    casas = ler_cardapio_do_belo_cafe()["unidades"]
    bh = next(casa for casa in casas if casa["slug"] == "bh")
    nomes = {"Entrada", "PRATOS", "SOBREMESA", "Drinks clássicos"}
    retiradas = [
        categoria for categoria in bh["categorias"] if categoria["nome"] in nomes
    ]
    assert len(retiradas) == 4
    assert all(categoria.get("ativo") is False for categoria in retiradas)
    sp = next(casa for casa in casas if casa["slug"] == "sp")
    assert all(categoria.get("ativo", True) for categoria in sp["categorias"])


@pytest.mark.django_db
def test_semeadura_nao_republica_categorias_retiradas():
    unidade = Unidade.objects.create(slug="bh", nome="BH")
    bh = ler_cardapio_do_belo_cafe()["unidades"][0]
    semear_cardapio({"unidades": [bh]})
    assert not Categoria.objetos.por_unidade(unidade).get(nome="Entrada").ativo


@pytest.mark.django_db
def test_atendente_nao_pode_disparar_pronto_mesmo_chamando_servico():
    unidade = Unidade.objects.create(slug="bh", nome="BH")
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)
    pedido = _criar_pedido(unidade, EstadoPedido.EM_PREPARO)
    with pytest.raises(PermissaoOperacionalNegada):
        transicionar_pedido(
            pedido_id=pedido.id,
            unidade=unidade,
            ator=atendente,
            para_estado=EstadoPedido.PRONTO,
        )
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.EM_PREPARO
    assert not pedido.eventos.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("papel", ["gerente_unidade", "admin_geral"])
def test_gestao_dispara_pronto_com_autoria(papel):
    unidade = Unidade.objects.create(slug="bh", nome="BH")
    pedido = _criar_pedido(unidade, EstadoPedido.EM_PREPARO)
    ator = _criar_operador(unidade, papel)
    transicionar_pedido(
        pedido_id=pedido.id,
        unidade=unidade,
        ator=ator,
        para_estado=EstadoPedido.PRONTO,
    )
    assert pedido.eventos.get().ator == ator


@pytest.mark.django_db
def test_cozinha_consulta_e_bloqueia_produto_sem_poder_alterar_preco():
    unidade = Unidade.objects.create(slug="bh", nome="BH")
    _, produto, _, _ = _criar_cardapio(unidade)
    ator = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)
    cliente = _cliente_autenticado(ator)
    token = _obter_token_csrf(cliente)
    base = "/api/administracao/unidades/bh"
    resposta = cliente.get(f"{base}/disponibilidade-cardapio/")
    assert resposta.status_code == 200
    assert resposta.json()["categorias"][0]["produtos"][0]["id"] == produto.id
    rota = f"{base}/produtos/{produto.id}/disponibilidade/"
    resposta = _requisicao_json(cliente, "patch", rota, {"disponivel": False}, token)
    assert resposta.status_code == 200
    produto.refresh_from_db()
    assert not produto.disponivel
    assert cliente.get(f"/api/unidades/bh/produtos/{produto.id}/").status_code == 404
    resposta = _requisicao_json(
        cliente, "patch", rota, {"disponivel": True, "preco": "0.01"}, token
    )
    assert resposta.status_code == 400
    assert (
        _requisicao_json(
            cliente, "patch", f"{base}/produtos/{produto.id}/", {"preco": "0.01"}, token
        ).status_code
        == 403
    )
    assert (
        _requisicao_json(
            cliente, "patch", rota, {"disponivel": True}, token
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_disponibilidade_exige_csrf_e_isolamento():
    unidade = Unidade.objects.create(slug="bh", nome="BH")
    outra = Unidade.objects.create(slug="sp", nome="SP")
    _, produto, _, _ = _criar_cardapio(outra)
    cliente = _cliente_autenticado(
        _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)
    )
    rota = f"/api/administracao/unidades/bh/produtos/{produto.id}/disponibilidade/"
    assert (
        _requisicao_json(cliente, "patch", rota, {"disponivel": False}, "").status_code
        == 403
    )
    token = _obter_token_csrf(cliente)
    assert (
        _requisicao_json(
            cliente, "patch", rota, {"disponivel": False}, token
        ).status_code
        == 404
    )
