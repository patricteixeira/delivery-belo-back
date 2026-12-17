from datetime import datetime
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client

from pagamentos.models import Pagamento
from pedidos.models import AdicionalItemPedido, ItemPedido, Pedido
from unidades.models import Unidade, VinculoUsuarioUnidade

pytestmark = pytest.mark.django_db
PERIODO = {"inicio": "2026-09-01", "fim": "2026-09-02"}
URL = "/api/administracao/unidades/bh/relatorios/financeiro/"
COMPARATIVO = "/api/administracao/relatorios/financeiro/comparativo/"


@pytest.fixture
def contexto():
    bh = Unidade.objects.create(nome="Belô BH", slug="bh")
    sp = Unidade.objects.create(nome="Belô SP", slug="sp")
    usuario = get_user_model().objects.create_user(username="gerente-financeiro")
    vinculo = VinculoUsuarioUnidade.objects.create(
        usuario=usuario, unidade=bh, papel="admin_geral"
    )
    cliente = Client()
    cliente.force_login(usuario)
    return cliente, bh, sp, vinculo


def registrar_venda(
    unidade,
    *,
    total="20.00",
    subtotal=None,
    desconto="0.00",
    frete="0.00",
    estado="aprovado",
    aprovado_em="2026-09-01T15:00:00+00:00",
):
    pedido = Pedido.objetos.por_unidade(unidade).create(
        unidade=unidade,
        numero=uuid4().hex,
        data_operacional="2026-08-30",
        estado="concluido",
        tipo_entrega="retirada",
        cliente_nome="Dado privado",
        cliente_telefone="+5531999999999",
        subtotal=subtotal or total,
        desconto=desconto,
        taxa_entrega=frete,
        total=total,
        tempo_estimado_min=15,
    )
    pagamento = Pagamento.objetos.por_unidade(unidade).create(
        unidade=unidade,
        pedido=pedido,
        estado=estado,
        valor=total,
        identificador_gateway=str(uuid4()),
        codigo_copia_e_cola="segredo-pix",
        expira_em=datetime.fromisoformat("2026-09-01T16:00:00+00:00"),
        aprovado_em=datetime.fromisoformat(aprovado_em) if aprovado_em else None,
        estornado_em=(
            datetime.fromisoformat("2026-10-10T15:00:00+00:00")
            if estado == "estornado"
            else None
        ),
    )
    return pedido, pagamento


def test_cinco_vendas_conferem_com_calculo_manual_e_estorno_posterior(contexto):
    cliente, bh, sp, _ = contexto
    # 50 - 5 + 8 = 53; + 20 = 73 válidos. Estorno de 30 separado.
    primeiro, _ = registrar_venda(
        bh, total="53.00", subtotal="50.00", desconto="5.00", frete="8.00"
    )
    primeiro.estado = "em_preparo"
    primeiro.save(update_fields=["estado"])
    registrar_venda(bh)
    registrar_venda(bh, total="30.00", estado="estornado")
    registrar_venda(bh, total="40.00", estado="pendente", aprovado_em=None)
    registrar_venda(bh, total="60.00", estado="expirado", aprovado_em=None)
    registrar_venda(sp, total="900.00")

    resposta = cliente.get(URL, PERIODO)

    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["resumo"] == {
        "faturamento_confirmado": "73.00",
        "pedidos_validos": 2,
        "ticket_medio": "36.50",
        "subtotal_itens": "70.00",
        "descontos": "5.00",
        "taxas_entrega": "8.00",
        "valor_estornado": "30.00",
        "devolucoes_parciais": "0.00",
        "pedidos_estornados": 1,
    }
    assert dados["dias"][0]["faturamento_confirmado"] == "73.00"
    assert dados["dias"][1]["faturamento_confirmado"] == "0.00"
    assert dados["periodo"] == {**PERIODO, "fuso_horario": "America/Sao_Paulo"}
    assert dados["dados_simulados"] is True
    assert "no-store" in resposta["Cache-Control"]
    assert not any(
        valor in resposta.content.decode()
        for valor in (
            "Dado privado",
            "+5531999999999",
            "segredo-pix",
            "identificador_gateway",
        )
    )


def test_financeiro_pagbank_isola_as_vendas_do_ambiente(contexto, settings):
    cliente, bh, _, _ = contexto
    registrar_venda(bh, total="100.00")
    _, sandbox = registrar_venda(bh, total="50.00")
    _, producao = registrar_venda(bh, total="20.00")
    for pagamento, ambiente in [(sandbox, "sandbox"), (producao, "producao")]:
        pagamento.ambiente_pagbank = ambiente
        pagamento.save(update_fields=["ambiente_pagbank"])

    settings.GATEWAY_PIX = "pagbank"
    for ambiente, total, simulado in [
        ("sandbox", "50.00", True),
        ("producao", "20.00", False),
    ]:
        settings.PAGBANK_AMBIENTE = ambiente
        dados = cliente.get(URL, PERIODO).json()
        assert dados["dados_simulados"] is simulado
        assert dados["resumo"]["faturamento_confirmado"] == total


def test_aprovacao_respeita_meia_noite_local_e_fim_inclusivo(contexto):
    cliente, bh, _, _ = contexto
    for instante, valor in [
        ("2026-09-01T02:59:59+00:00", "100.00"),
        ("2026-09-01T03:00:00+00:00", "10.00"),
        ("2026-09-03T02:59:59+00:00", "20.00"),
        ("2026-09-03T03:00:00+00:00", "200.00"),
    ]:
        registrar_venda(bh, total=valor, aprovado_em=instante)
    registrar_venda(bh, aprovado_em=None)
    dados = cliente.get(URL, PERIODO).json()
    assert dados["resumo"]["faturamento_confirmado"] == "30.00"
    assert [dia["faturamento_confirmado"] for dia in dados["dias"]] == [
        "10.00",
        "20.00",
    ]


def test_itens_somam_adicionais_sem_multiplicar_quantidade_e_preservam_historico(
    contexto,
):
    cliente, bh, _, _ = contexto
    pedido, _ = registrar_venda(bh, total="44.00")
    item = ItemPedido.objects.create(
        pedido=pedido,
        nome_snapshot="Café antigo",
        categoria_nome_snapshot="Bebidas",
        preco_unitario_snapshot="10.00",
        quantidade=2,
    )
    for valor in ["2.00", "3.00"]:
        AdicionalItemPedido.objects.create(
            item=item, nome_snapshot="Extra", acrescimo_preco_snapshot=valor
        )
    ItemPedido.objects.create(
        pedido=pedido,
        nome_snapshot="Café antigo",
        preco_unitario_snapshot="14.00",
        quantidade=1,
    )
    estornado, _ = registrar_venda(bh, estado="estornado")
    ItemPedido.objects.create(
        pedido=estornado,
        nome_snapshot="Não incluir",
        preco_unitario_snapshot="20.00",
        quantidade=1,
    )
    dados = cliente.get(URL, PERIODO).json()
    assert dados["produtos"] == [
        {"nome": "Café antigo", "quantidade": 3, "valor_itens": "44.00"}
    ]
    assert dados["categorias"] == [
        {"nome": "Bebidas", "quantidade": 2, "valor_itens": "30.00"},
        {"nome": "Categoria não registrada", "quantidade": 1, "valor_itens": "14.00"},
    ]


def test_sem_vendas_retorna_zeros_e_dias_sem_movimento(contexto):
    cliente, *_ = contexto
    dados = cliente.get(URL, PERIODO).json()
    assert dados["resumo"]["ticket_medio"] == "0.00"
    assert dados["resumo"]["pedidos_validos"] == 0
    assert dados["produtos"] == dados["categorias"] == []
    assert [dia["data"] for dia in dados["dias"]] == ["2026-09-01", "2026-09-02"]


@pytest.mark.parametrize(
    "parametros",
    [
        {},
        {"inicio": "2026-09-01"},
        {"inicio": "2026-09-03", "fim": "2026-09-01"},
        {"inicio": "2026-02-30", "fim": "2026-03-01"},
        {"inicio": "2025-01-01", "fim": "2026-01-02"},
        {"inicio": "20260901", "fim": "2026-09-02"},
        {"inicio": "9999-12-31", "fim": "9999-12-31"},
    ],
)
def test_rejeita_periodo_invalido(contexto, parametros):
    resposta = contexto[0].get(URL, parametros)
    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"


def test_aceita_ano_bissexto_e_limite_366_dias(contexto):
    resposta = contexto[0].get(URL, {"inicio": "2024-01-01", "fim": "2024-12-31"})
    assert resposta.status_code == 200
    assert len(resposta.json()["dias"]) == 366


@pytest.mark.parametrize(
    ("papel", "esperado"), [("admin_geral", 200), ("gerente_unidade", 200)]
)
def test_financeiro_bh_permite_gestao_apenas_na_propria_unidade(
    contexto, papel, esperado
):
    cliente, _, _, vinculo = contexto
    vinculo.papel = papel
    vinculo.save()
    assert cliente.get(URL, PERIODO).status_code == esperado
    assert cliente.get(URL.replace("/bh/", "/sp/"), PERIODO).status_code == 403


def test_revalida_vinculo_papel_e_unidade_em_cada_leitura(contexto):
    cliente, bh, _, vinculo = contexto
    assert Client().get(URL, PERIODO).status_code == 401
    vinculo.papel = "atendente"
    vinculo.save()
    assert cliente.get(URL, PERIODO).status_code == 403
    vinculo.papel = "admin_geral"
    vinculo.ativo = False
    vinculo.save()
    assert cliente.get(URL, PERIODO).status_code == 403
    bh.ativo = False
    bh.save()
    assert cliente.get(URL, PERIODO).status_code == 404


def test_comparativo_exige_gestao_em_cada_unidade_e_calcula_ticket_ponderado(contexto):
    cliente, bh, sp, vinculo = contexto
    vinculo.papel = "atendente"
    vinculo.save()
    assert cliente.get(COMPARATIVO, PERIODO).status_code == 403
    vinculo.papel = "gerente_unidade"
    vinculo.save()
    outro = VinculoUsuarioUnidade.objects.create(
        usuario=vinculo.usuario, unidade=sp, papel="atendente"
    )
    registrar_venda(bh, total="10.00")
    registrar_venda(sp, total="90.00")
    registrar_venda(sp, total="50.00")
    dados = cliente.get(COMPARATIVO, PERIODO).json()
    assert [linha["unidade"]["slug"] for linha in dados["unidades"]] == ["bh"]
    outro.papel = "gerente_unidade"
    outro.save()
    dados = cliente.get(COMPARATIVO, PERIODO).json()
    assert dados["resumo"]["faturamento_confirmado"] == "150.00"
    assert dados["resumo"]["ticket_medio"] == "50.00"
    assert dados["resumo"]["pedidos_validos"] == 3
    sp.ativo = False
    sp.save()
    assert len(cliente.get(COMPARATIVO, PERIODO).json()["unidades"]) == 1


def test_ticket_arredonda_meio_centavo_para_cima(contexto):
    cliente, bh, _, _ = contexto
    registrar_venda(bh, total="1.00")
    registrar_venda(bh, total="1.01")
    assert cliente.get(URL, PERIODO).json()["resumo"]["ticket_medio"] == "1.01"


def test_estorno_durante_leitura_nao_mistura_resumo_com_itens_de_outro_instante(
    contexto,
):
    cliente, bh, _, _ = contexto
    pedido, pagamento = registrar_venda(bh)
    ItemPedido.objects.create(
        pedido=pedido,
        nome_snapshot="Café",
        preco_unitario_snapshot="20.00",
        quantidade=1,
    )
    estornou = False

    def intercalar_estorno(executar, sql, parametros, muitos, contexto_sql):
        nonlocal estornou
        resultado = executar(sql, parametros, muitos, contexto_sql)
        # Simula uma atualização já confirmada entre as leituras do relatório.
        if not estornou and "GROUP BY" in sql and "pagamentos_pagamento" in sql:
            estornou = True
            Pagamento.objetos.por_unidade(bh).filter(pk=pagamento.pk).update(
                estado="estornado"
            )
        return resultado

    with connection.execute_wrapper(intercalar_estorno):
        dados = cliente.get(URL, PERIODO).json()
    assert estornou
    assert dados["resumo"]["faturamento_confirmado"] == "20.00"
    assert dados["produtos"] == [
        {"nome": "Café", "quantidade": 1, "valor_itens": "20.00"}
    ]
    assert (
        cliente.get(URL, PERIODO).json()["resumo"]["faturamento_confirmado"] == "0.00"
    )
