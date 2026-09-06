from datetime import datetime
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from pedidos.models import AdicionalItemPedido, EventoPedido, ItemPedido, Pedido
from unidades.models import Unidade, VinculoUsuarioUnidade

pytestmark = pytest.mark.django_db
URL = "/api/administracao/unidades/bh/pedidos/historico/"
PERIODO = {"inicio": "2026-09-01", "fim": "2026-09-02"}


@pytest.fixture
def contexto():
    bh = Unidade.objects.create(nome="Belô BH", slug="bh")
    sp = Unidade.objects.create(nome="Belô SP", slug="sp")
    usuario = get_user_model().objects.create_user(username="historico")
    vinculo = VinculoUsuarioUnidade.objects.create(
        usuario=usuario, unidade=bh, papel="atendente"
    )
    cliente = Client(enforce_csrf_checks=True)
    cliente.force_login(usuario)
    return cliente, bh, sp, vinculo


def registrar(
    unidade, *, estado="concluido", numero=None, criado_em="2026-09-01T15:00:00+00:00"
):
    pedido = Pedido.objetos.por_unidade(unidade).create(
        unidade=unidade,
        numero=numero or uuid4().hex,
        data_operacional="2026-08-30",
        estado=estado,
        tipo_entrega="entrega",
        cliente_nome="Cliente do histórico",
        cliente_telefone="+5531999999999",
        endereco={"logradouro": "Rua do teste"},
        observacoes="Sem açúcar",
        subtotal="30.00",
        desconto="2.00",
        taxa_entrega="5.00",
        total="33.00",
        tempo_estimado_min=20,
    )
    Pedido.objetos.por_unidade(unidade).filter(pk=pedido.pk).update(
        criado_em=datetime.fromisoformat(criado_em)
    )
    item = ItemPedido.objects.create(
        pedido=pedido,
        nome_snapshot="Café original",
        preco_unitario_snapshot="12.00",
        quantidade=2,
        observacao="Bem quente",
    )
    AdicionalItemPedido.objects.create(
        item=item, nome_snapshot="Leite original", acrescimo_preco_snapshot="3.00"
    )
    return pedido


def test_lista_e_detalhe_exigem_sessao(contexto):
    _, bh, _, _ = contexto
    pedido = registrar(bh)
    for rota in (URL, f"{URL}{pedido.pk}/"):
        resposta = Client().get(rota, PERIODO)
        assert resposta.status_code == 401
        assert resposta.json()["erro"]["codigo"] == "NAO_AUTENTICADO"


@pytest.mark.parametrize("papel", ["atendente", "gerente_unidade", "admin_geral"])
def test_historico_permite_operadores_ativos_da_unidade(contexto, papel):
    cliente, bh, _, vinculo = contexto
    vinculo.papel = papel
    vinculo.save()
    pedido = registrar(bh)
    resposta = cliente.get(URL, PERIODO)
    assert resposta.status_code == 200
    assert resposta.json()["pedidos"][0]["id"] == pedido.pk
    assert cliente.get(f"{URL}{pedido.pk}/").status_code == 200
    assert "no-store" in resposta["Cache-Control"]


def test_lista_paginada_isola_unidade_ordena_e_minimiza_dados(contexto):
    cliente, bh, sp, _ = contexto
    pedidos = [registrar(bh) for _ in range(21)]
    registrar(sp)
    primeira = cliente.get(URL, PERIODO).json()
    segunda = cliente.get(URL, {**PERIODO, "pagina": 2}).json()
    assert primeira["unidade"]["slug"] == "bh"
    assert primeira["paginacao"] == {
        "pagina": 1,
        "por_pagina": 20,
        "total": 21,
        "paginas": 2,
    }
    assert [p["id"] for p in primeira["pedidos"]] == [
        p.pk for p in reversed(pedidos[1:])
    ]
    assert [p["id"] for p in segunda["pedidos"]] == [pedidos[0].pk]
    resumo = primeira["pedidos"][0]
    assert resumo["total"] == "33.00"
    assert resumo["cliente_nome"] == "Cliente do histórico"
    assert (
        not {"cliente_telefone", "endereco", "itens", "codigo_publico"} & resumo.keys()
    )


def test_filtra_criacao_no_fuso_inclusive_sem_usar_data_operacional(contexto):
    cliente, bh, _, _ = contexto
    registrar(bh, criado_em="2026-09-01T02:59:59+00:00")
    primeiro = registrar(bh, criado_em="2026-09-01T03:00:00+00:00")
    ultimo = registrar(bh, criado_em="2026-09-03T02:59:59+00:00")
    registrar(bh, criado_em="2026-09-03T03:00:00+00:00")
    resposta = cliente.get(URL, PERIODO).json()
    assert [p["id"] for p in resposta["pedidos"]] == [ultimo.pk, primeiro.pk]
    bh.fuso_horario = "America/Manaus"
    bh.save()
    assert cliente.get(URL, PERIODO).json()["paginacao"]["total"] == 2
    assert primeiro.pk not in [
        p["id"] for p in cliente.get(URL, PERIODO).json()["pedidos"]
    ]


def test_filtra_estado_e_numero_sem_distinguir_maiusculas(contexto):
    cliente, bh, _, _ = contexto
    alvo = registrar(bh, numero="BH-042", estado="cancelado")
    registrar(bh, numero="BH-0420", estado="concluido")
    registrar(bh, numero="BH-043", estado="cancelado")
    resposta = cliente.get(
        URL, {**PERIODO, "estado": "cancelado", "numero": " bh-042 "}
    )
    assert resposta.status_code == 200
    assert [p["id"] for p in resposta.json()["pedidos"]] == [alvo.pk]


@pytest.mark.parametrize(
    "estado", ["criado", "confirmado", "em_preparo", "pronto", "concluido", "cancelado"]
)
def test_historico_consulta_todos_os_estados_sem_mudar_a_fila(contexto, estado):
    cliente, bh, _, _ = contexto
    pedido = registrar(bh, estado=estado)
    resposta = cliente.get(URL, {**PERIODO, "estado": estado})
    assert resposta.status_code == 200
    assert resposta.json()["pedidos"][0]["id"] == pedido.pk
    if estado in ("concluido", "cancelado"):
        assert (
            cliente.get(URL.replace("historico/", ""), {"estado": estado}).status_code
            == 400
        )


@pytest.mark.parametrize(
    "filtros",
    [
        {},
        {"inicio": "2026-09-01"},
        {**PERIODO, "inicio": "invalida"},
        {**PERIODO, "fim": "2026-08-01"},
        {**PERIODO, "fim": "2027-09-02"},
        {**PERIODO, "estado": "inventado"},
        {**PERIODO, "pagina": 0},
        {**PERIODO, "pagina": "1.5"},
        {**PERIODO, "pagina": 100001},
        {**PERIODO, "numero": "x" * 33},
    ],
)
def test_rejeita_filtros_invalidos(contexto, filtros):
    cliente, _, _, _ = contexto
    resposta = cliente.get(URL, filtros)
    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"


def test_intervalo_bissexto_vazio_e_pagina_inexistente(contexto):
    cliente, _, _, _ = contexto
    resposta = cliente.get(URL, {"inicio": "2024-01-01", "fim": "2024-12-31"})
    assert resposta.status_code == 200
    assert resposta.json()["pedidos"] == []
    assert resposta.json()["paginacao"] == {
        "pagina": 1,
        "por_pagina": 20,
        "total": 0,
        "paginas": 1,
    }
    assert cliente.get(URL, {**PERIODO, "pagina": 2}).status_code == 400


def test_detalhe_usa_snapshots_e_motivo_sem_vazar_metadados(contexto):
    cliente, bh, _, _ = contexto
    pedido = registrar(bh, estado="cancelado")
    EventoPedido.objects.create(
        pedido=pedido,
        tipo="pedido_cancelado",
        de_estado="criado",
        para_estado="cancelado",
        detalhes={"motivo": "Cliente desistiu", "referencia_pagamento": "privada"},
    )
    resposta = cliente.get(f"{URL}{pedido.pk}/")
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["id"] == pedido.pk
    assert corpo["itens"][0]["nome"] == "Café original"
    assert corpo["itens"][0]["adicionais"][0]["nome"] == "Leite original"
    assert corpo["valores"]["total"] == "33.00"
    assert corpo["eventos"][0]["motivo"] == "Cliente desistiu"
    assert "codigo_publico" not in corpo
    assert "privada" not in resposta.content.decode()
    assert "no-store" in resposta["Cache-Control"]
    assert cliente.post(f"{URL}{pedido.pk}/").status_code in (403, 405)
    pedido.refresh_from_db()
    assert pedido.estado == "cancelado"


def test_detalhe_de_outra_unidade_e_vinculo_revogado(contexto):
    cliente, bh, sp, vinculo = contexto
    local = registrar(bh)
    externo = registrar(sp)
    assert cliente.get(f"{URL}{externo.pk}/").status_code == 404
    assert cliente.get(f"{URL}99999999/").status_code == 404
    assert cliente.get(URL.replace("/bh/", "/sp/"), PERIODO).status_code == 403
    vinculo.ativo = False
    vinculo.save()
    for rota in (URL, f"{URL}{local.pk}/"):
        assert cliente.get(rota, PERIODO).status_code == 403


def test_unidade_inativa_nao_expoe_historico(contexto):
    cliente, bh, _, _ = contexto
    pedido = registrar(bh)
    assert cliente.get(URL, PERIODO).status_code == 200
    bh.ativo = False
    bh.save()
    assert cliente.get(URL, PERIODO).status_code == 404
    assert cliente.get(f"{URL}{pedido.pk}/").status_code == 404
