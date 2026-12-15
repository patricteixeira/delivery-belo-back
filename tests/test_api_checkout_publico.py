from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from cardapio.models import Categoria, Produto
from pagamentos.gateway import GatewayPixFalso, GatewayPixIndisponivel
from pagamentos.models import CobrancaFalsa, EstadoPagamento, Pagamento
from pagamentos.servicos import expirar_pagamento
from pedidos.models import EstadoPedido, Pedido
from unidades.models import (
    CupomPromocional,
    PapelUsuarioUnidade,
    Unidade,
    VinculoUsuarioUnidade,
)


@pytest.fixture(autouse=True)
def ambiente_checkout(monkeypatch):
    cache.clear()
    monkeypatch.setattr(
        "unidades.servicos.timezone.now", lambda: datetime(2026, 9, 4, 15, tzinfo=UTC)
    )
    yield
    cache.clear()


@pytest.fixture
def carrinho():
    unidade = Unidade.objects.create(
        nome="Casa BH",
        slug="bh-checkout",
        horarios_funcionamento=[{"dia_semana": 4, "abre": "08:00", "fecha": "18:00"}],
    )
    categoria = Categoria.objetos.por_unidade(unidade).create(
        unidade=unidade, nome="Cafés"
    )
    produto = Produto.objetos.por_unidade(unidade).create(
        unidade=unidade, categoria=categoria, nome="Espresso", preco=Decimal("10.00")
    )
    return unidade, {
        "slug_unidade": unidade.slug,
        "tipo_entrega": "retirada",
        "cliente_nome": "Maria Silva",
        "cliente_telefone": "31999990000",
        "observacoes": "Dado privado",
        "itens": [{"produto_id": produto.id, "quantidade": 2}],
    }


def criar_checkout(dados):
    return APIClient(enforce_csrf_checks=True).post(
        "/api/pedidos/", dados, format="json"
    )


ENDERECO_ENTREGA = {
    "cep": "30110-000",
    "logradouro": "Rua da Bahia",
    "numero": "100",
    "bairro": "Centro",
    "cidade": "Belo Horizonte",
    "complemento": "",
}


@pytest.mark.django_db
def test_checkout_respeita_limite_de_unidades_publicadas(carrinho, settings):
    unidade, dados = carrinho
    settings.UNIDADES_CHECKOUT_PUBLICO = ["bh"]
    assert unidade.slug != "bh"
    assert (
        APIClient().post("/api/pedidos/cotar/", dados, format="json").status_code == 404
    )
    assert APIClient().post("/api/pedidos/", dados, format="json").status_code == 404


@pytest.mark.django_db
def test_checkout_publicado_exige_dados_de_pagamento(carrinho, settings):
    unidade, dados = carrinho
    settings.UNIDADES_CHECKOUT_PUBLICO = [unidade.slug]
    resposta = APIClient().post("/api/pedidos/", dados, format="json")
    assert resposta.status_code == 400
    assert Pedido.objetos.por_unidade(unidade).count() == 0


@pytest.mark.django_db
def test_primeira_compra_bh_aplica_desconto_sem_codigo_e_reserva_ate_pagamento(
    carrinho,
):
    unidade, dados = carrinho
    unidade.desconto_primeira_compra_automatico = True
    unidade.save(update_fields=["desconto_primeira_compra_automatico"])
    dados.update(tipo_entrega="entrega", endereco=ENDERECO_ENTREGA)
    unidade.valor_frete = Decimal("5.00")
    unidade.save(update_fields=["valor_frete"])
    cotacao = APIClient().post("/api/pedidos/cotar/", dados, format="json")
    assert cotacao.status_code == 200
    assert cotacao.json()["desconto_primeira_compra"] is True
    assert cotacao.json()["taxa_entrega"] == "5.00"
    assert cotacao.json()["total"] == "23.00"
    primeira = criar_checkout({**dados, "total_conferido": "23.00"})
    assert primeira.status_code == 201
    assert primeira.json()["pagamento"]["valor"] == "23.00"
    assert primeira.json()["desconto_primeira_compra"] is True
    assert criar_checkout({**dados, "total_conferido": "23.00"}).status_code == 400
    pedido = Pedido.objetos.por_unidade(unidade).get()
    Pagamento.objetos.por_unidade(unidade).filter(pedido=pedido).update(
        estado=EstadoPagamento.APROVADO
    )
    dados["cliente_telefone"] = "+55 31 999990000"
    posterior = APIClient().post("/api/pedidos/cotar/", dados, format="json")
    assert posterior.json()["desconto"] == "0.00"
    assert posterior.json()["total"] == "25.00"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("percentual", "desconto", "codigo"), [(5, "2.00", ""), (15, "3.00", "BRUNCH")]
)
def test_cupom_promocional_concorre_com_desconto_automatico_sem_somar(
    carrinho, percentual, desconto, codigo
):
    unidade, dados = carrinho
    unidade.desconto_primeira_compra_automatico = True
    unidade.save(update_fields=["desconto_primeira_compra_automatico"])
    CupomPromocional.objetos.por_unidade(unidade).create(
        unidade=unidade, codigo="BRUNCH", percentual=percentual
    )
    cotacao = APIClient().post(
        "/api/pedidos/cotar/", {**dados, "cupom_codigo": "brunch"}, format="json"
    )
    assert cotacao.status_code == 200
    assert cotacao.json()["desconto"] == desconto
    assert cotacao.json()["cupom_codigo"] == codigo


@pytest.mark.django_db
def test_checkout_reserva_cupom_para_a_primeira_compra(carrinho):
    unidade, dados = carrinho
    unidade.codigo_cupom_primeira_compra = "BELO10"
    unidade.save(update_fields=["codigo_cupom_primeira_compra"])
    dados["cupom_codigo"] = "belo10"
    cotacao = APIClient().post("/api/pedidos/cotar/", dados, format="json")
    assert cotacao.status_code == 200
    assert cotacao.json()["desconto"] == "2.00"
    assert cotacao.json()["total"] == "18.00"
    primeira = criar_checkout(dados)
    assert primeira.status_code == 201
    assert primeira.json()["pagamento"]["valor"] == "18.00"
    pedido = Pedido.objetos.por_unidade(unidade).get()
    assert pedido.cupom_codigo_snapshot == "BELO10"
    assert criar_checkout(dados).status_code == 400
    Pagamento.objetos.por_unidade(unidade).filter(pedido=pedido).update(
        estado=EstadoPagamento.APROVADO
    )
    dados["cliente_telefone"] = "+55 (31) 99999-0000"
    assert criar_checkout(dados).status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("subtotal", "metros", "taxa", "prazo"),
    [
        ("70.00", 5000, "13.99", 32),
        ("70.01", 5000, "0.00", 32),
        ("80.00", 5001, "14.99", 33),
    ],
)
def test_cotacao_aplica_frete_gratis_so_acima_do_subtotal_e_ate_o_limite(
    carrinho,
    monkeypatch,
    subtotal,
    metros,
    taxa,
    prazo,
):
    unidade, dados = carrinho
    unidade.modo_frete = "por_distancia"
    unidade.desconto_primeira_compra_automatico = True
    unidade.faixas_distancia = [
        {"ate_km": "5.00", "valor": "13.99", "tempo_minutos": 32},
        {"ate_km": "5.50", "valor": "14.99", "tempo_minutos": 33},
    ]
    unidade.frete_gratis_condicionado = {"ate_km": "5.00", "acima_subtotal": "70.00"}
    unidade.save()
    Produto.objetos.por_unidade(unidade).update(preco=Decimal(subtotal))
    dados["itens"][0]["quantidade"] = 1
    dados.update(tipo_entrega="entrega", endereco=ENDERECO_ENTREGA)
    monkeypatch.setattr("pedidos.servicos.distancia_por_trajeto", lambda *_: metros)

    resposta = APIClient().post("/api/pedidos/cotar/", dados, format="json")
    assert resposta.status_code == 200
    assert resposta.json()["taxa_entrega"] == taxa
    assert resposta.json()["tempo_estimado_min"] == prazo
    assert resposta.json()["desconto_primeira_compra"] is True


@pytest.mark.django_db
def test_cotacao_por_distancia_usa_trajeto_no_servidor_e_limite_de_entrega(
    carrinho,
    monkeypatch,
    settings,
):
    from io import BytesIO

    unidade, dados = carrinho
    unidade.modo_frete = "por_distancia"
    unidade.endereco = {
        **ENDERECO_ENTREGA,
        "logradouro": "Rua Sergipe",
        "numero": "1329",
    }
    unidade.faixas_distancia = [
        {"ate_km": "1.00", "valor": "7.99", "tempo_minutos": 23},
        {"ate_km": "2.00", "valor": "9.99", "tempo_minutos": 27},
    ]
    unidade.save(update_fields=["modo_frete", "endereco", "faixas_distancia"])
    settings.GOOGLE_ROUTES_CHAVE = "chave-de-teste"
    distancia = 1210
    chamadas = []

    def resposta_rotas(requisicao, **_opcoes):
        chamadas.append(requisicao)
        import json

        local = {"geocoderStatus": {}, "type": ["street_address"]}
        return BytesIO(
            json.dumps(
                {
                    "routes": [{"distanceMeters": distancia}],
                    "geocodingResults": {"origin": local, "destination": local},
                }
            ).encode()
        )

    monkeypatch.setattr(
        "urllib.request.OpenerDirector.open",
        lambda _self, *args, **opcoes: resposta_rotas(*args, **opcoes),
    )
    dados.update(tipo_entrega="entrega", endereco=ENDERECO_ENTREGA, distancia_km="0.10")
    cotacao = APIClient().post("/api/pedidos/cotar/", dados, format="json")
    assert cotacao.status_code == 200
    assert cotacao.json()["taxa_entrega"] == "9.99"
    assert cotacao.json()["tempo_estimado_min"] == 27
    assert (
        chamadas[0].full_url
        == "https://routes.googleapis.com/directions/v2:computeRoutes"
    )
    unidade.frete_gratis_distancia = True
    unidade.save(update_fields=["frete_gratis_distancia"])
    pedido = criar_checkout(dados)
    assert pedido.status_code == 201
    assert pedido.json()["taxa_entrega"] == "0.00"
    assert pedido.json()["tempo_estimado_min"] == 27
    distancia = 2001
    assert criar_checkout(dados).status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("extra", "x" * 4096),
        ("cep", "BH30110000"),
        ("logradouro", "x" * 201),
        ("numero", "x" * 31),
        ("complemento", "x" * 201),
        ("bairro", "x" * 101),
        ("cidade", "x" * 101),
        ("bairro", {"valor": "Centro"}),
        ("cidade", ["Belo Horizonte"]),
        ("numero", 123),
        ("bairro", "Centro\x00"),
        ("complemento", "Piso\n2"),
    ],
)
def test_checkout_recusa_endereco_fora_do_contrato(carrinho, campo, valor):
    unidade, dados = carrinho
    dados.update(tipo_entrega="entrega", endereco={**ENDERECO_ENTREGA, campo: valor})

    resposta = criar_checkout(dados)

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"
    assert not Pedido.objetos.por_unidade(unidade).exists()
    assert not CobrancaFalsa.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("cep", ["30110-000", "30110000"])
def test_checkout_aceita_campos_nos_limites_e_normaliza_espacos(carrinho, cep):
    unidade, dados = carrinho
    endereco = {
        "cep": cep,
        "logradouro": "Á" * 200,
        "numero": "1" * 30,
        "bairro": "B" * 100,
        "cidade": "C" * 100,
        "complemento": "D" * 200,
    }
    dados.update(tipo_entrega="entrega", endereco={**endereco, "cep": f" {cep} "})

    resposta = criar_checkout(dados)

    assert resposta.status_code == 201
    assert Pedido.objetos.por_unidade(unidade).get().endereco == endereco


@pytest.mark.django_db
def test_checkout_recalcula_dinheiro_e_cria_pedido_com_cobranca(carrinho):
    unidade, dados = carrinho
    dados.update(total="0.01", taxa_entrega="0.00", desconto="999.00")
    dados["itens"][0]["preco"] = "0.01"

    resposta = criar_checkout(dados)

    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["total"] == "20.00"
    assert corpo["pagamento"]["valor"] == "20.00"
    assert corpo["pagamento"]["copia_e_cola"]
    assert corpo["pagamento"]["expira_em"]
    pedido = Pedido.objetos.por_unidade(unidade).get()
    assert pedido.estado == EstadoPedido.CRIADO
    assert pedido.itens.get().preco_unitario_snapshot == Decimal("10.00")


@pytest.mark.django_db
def test_acompanhamento_por_token_nao_expoe_dados_pessoais(carrinho):
    unidade, dados = carrinho
    criacao = criar_checkout(dados)
    assert criacao.status_code == 201
    codigo = criacao.json()["codigo_publico"]

    resposta = APIClient().get(f"/api/pedidos/{codigo}/")

    assert resposta.status_code == 200
    assert set(resposta.json()) == {
        "codigo_publico",
        "numero",
        "estado",
        "tipo_entrega",
        "subtotal",
        "taxa_entrega",
        "total",
        "tempo_estimado_min",
        "pagamento",
        "whatsapp_vinculado",
    }
    assert "no-store" in resposta["Cache-Control"]
    assert "Maria" not in resposta.content.decode()
    assert "31999990000" not in resposta.content.decode()
    pedido = Pedido.objetos.por_unidade(unidade).get()
    assert APIClient().get(f"/api/pedidos/{pedido.id}/").status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize(
    "defeito", ["vazio", "quantidade", "produto", "telefone", "endereco"]
)
def test_checkout_invalido_nao_cria_pedido_ou_cobranca(carrinho, defeito):
    unidade, dados = carrinho
    if defeito == "vazio":
        dados["itens"] = []
    elif defeito == "quantidade":
        dados["itens"][0]["quantidade"] = 0
    elif defeito == "produto":
        dados["itens"][0]["produto_id"] = 999999
    elif defeito == "telefone":
        dados["cliente_telefone"] = "123"
    else:
        dados["tipo_entrega"] = "entrega"

    resposta = criar_checkout(dados)

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"
    assert not Pedido.objetos.por_unidade(unidade).exists()
    assert not CobrancaFalsa.objects.exists()


@pytest.mark.django_db
def test_checkout_revalida_expediente_no_servidor(carrinho):
    unidade, dados = carrinho
    unidade.horarios_funcionamento = []
    unidade.save(update_fields=["horarios_funcionamento"])

    resposta = criar_checkout(dados)

    assert resposta.status_code == 400
    assert not Pedido.objetos.por_unidade(unidade).exists()


@pytest.mark.django_db
def test_equipe_pausa_e_reativa_cardapio_respeitando_expediente(
    carrinho, django_user_model, monkeypatch
):
    unidade, dados = carrinho
    atendente = django_user_model.objects.create_user(username="atendente-cardapio")
    VinculoUsuarioUnidade.objects.create(
        usuario=atendente, unidade=unidade, papel=PapelUsuarioUnidade.ATENDENTE
    )
    outra = Unidade.objects.create(nome="Outra casa", slug="outra-casa")
    cliente = APIClient()
    equipe = APIClient(enforce_csrf_checks=True)
    equipe.force_login(atendente)
    equipe.get("/api/autenticacao/csrf/")
    csrf = equipe.cookies["csrftoken"].value
    rota = f"/api/administracao/unidades/{unidade.slug}/pausa-cardapio/"
    informacoes = f"/api/unidades/{unidade.slug}/informacoes/"

    assert cliente.get(rota).status_code == 401
    assert (
        equipe.patch(rota, {"cardapio_pausado": True}, format="json").status_code == 403
    )
    rota_outra = f"/api/administracao/unidades/{outra.slug}/pausa-cardapio/"
    assert (
        equipe.patch(
            rota_outra, {"cardapio_pausado": True}, format="json", HTTP_X_CSRFTOKEN=csrf
        ).status_code
        == 403
    )
    assert equipe.get(rota).json()["estado_cardapio"] == "aberto"

    def marcar(pausado):
        return equipe.patch(
            rota, {"cardapio_pausado": pausado}, format="json", HTTP_X_CSRFTOKEN=csrf
        )

    assert marcar(True).json() == {
        "cardapio_pausado": True,
        "estado_cardapio": "pausado",
    }
    estado = cliente.get(informacoes).json()
    assert estado["estado_cardapio"] == "pausado"
    assert estado["aberto_agora"] is False
    for destino in ("/api/pedidos/cotar/", "/api/pedidos/"):
        resposta = cliente.post(destino, dados, format="json")
        assert resposta.status_code == 400
        assert "pausado" in resposta.json()["erro"]["mensagem"]
    assert not Pedido.objetos.por_unidade(unidade).exists()
    assert not CobrancaFalsa.objects.exists()

    monkeypatch.setattr(
        "unidades.servicos.timezone.now", lambda: datetime(2026, 9, 4, 21, tzinfo=UTC)
    )
    assert marcar(False).json() == {
        "cardapio_pausado": False,
        "estado_cardapio": "fechado",
    }
    assert cliente.get(informacoes).json()["estado_cardapio"] == "fechado"
    assert criar_checkout(dados).status_code == 400

    monkeypatch.setattr(
        "unidades.servicos.timezone.now", lambda: datetime(2026, 9, 4, 15, tzinfo=UTC)
    )
    assert cliente.get(informacoes).json()["estado_cardapio"] == "aberto"
    assert criar_checkout(dados).status_code == 201


@pytest.mark.django_db
def test_checkout_nao_aceita_produto_de_outra_unidade(carrinho):
    unidade, dados = carrinho
    outra = Unidade.objects.create(
        nome="SP", slug="sp", horarios_funcionamento=unidade.horarios_funcionamento
    )
    dados["slug_unidade"] = outra.slug

    assert criar_checkout(dados).status_code == 400
    assert not Pedido.objetos.sem_escopo().exists()


@pytest.mark.django_db
def test_falha_do_gateway_desfaz_pedido_itens_e_eventos(carrinho, monkeypatch):
    unidade, dados = carrinho
    gateway = Mock()
    gateway.criar_cobranca.side_effect = GatewayPixIndisponivel("Indisponível")
    monkeypatch.setattr("pagamentos.servicos.obter_gateway", lambda: gateway)

    resposta = criar_checkout(dados)

    assert resposta.status_code == 503
    assert resposta.json()["erro"]["codigo"] == "PAGAMENTO_INDISPONIVEL"
    assert not Pedido.objetos.por_unidade(unidade).exists()
    assert not Pagamento.objetos.por_unidade(unidade).exists()


@pytest.mark.django_db
def test_regeneracao_preserva_tentativa_expirada(carrinho):
    unidade, dados = carrinho
    criacao = criar_checkout(dados)
    assert criacao.status_code == 201
    codigo = criacao.json()["codigo_publico"]
    primeiro = Pagamento.objetos.por_unidade(unidade).get()
    GatewayPixFalso().expirar(primeiro.identificador_gateway)
    expirar_pagamento(primeiro.id)

    resposta = APIClient().post(f"/api/pedidos/{codigo}/pagamentos/", {}, format="json")

    assert resposta.status_code == 201
    assert Pagamento.objetos.por_unidade(unidade).count() == 2
    primeiro.refresh_from_db()
    assert primeiro.estado == EstadoPagamento.EXPIRADO
    assert resposta.json()["pagamento"]["copia_e_cola"] != primeiro.codigo_copia_e_cola


@pytest.mark.django_db
def test_regeneracao_recusa_cobranca_viva(carrinho):
    unidade, dados = carrinho
    criacao = criar_checkout(dados)
    assert criacao.status_code == 201
    codigo = criacao.json()["codigo_publico"]

    resposta = APIClient().post(f"/api/pedidos/{codigo}/pagamentos/", {}, format="json")

    assert resposta.status_code == 409
    assert Pagamento.objetos.por_unidade(unidade).count() == 1


@pytest.mark.django_db
def test_checkout_limita_dez_tentativas_por_ip(carrinho):
    _, dados = carrinho
    dados["itens"] = []
    for _ in range(10):
        assert criar_checkout(dados).status_code == 400
    assert criar_checkout(dados).status_code == 429


@pytest.mark.django_db
def test_codigo_publico_inexistente_devolve_404():
    resposta = APIClient().get("/api/pedidos/nao-existe/")
    assert resposta.status_code == 404
    assert resposta.json()["erro"]["codigo"] == "NAO_ENCONTRADO"


@pytest.mark.django_db
def test_total_fora_da_precisao_monetaria_e_recusado_sem_erro_interno(carrinho):
    unidade, dados = carrinho
    Produto.objetos.por_unidade(unidade).update(preco=Decimal("999999.99"))

    resposta = criar_checkout(dados)

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"
    assert not Pedido.objetos.por_unidade(unidade).exists()


@pytest.mark.django_db
def test_checkout_respeita_limite_de_tamanho_do_corpo(carrinho, settings):
    unidade, dados = carrinho
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 1000
    dados["preenchimento_teste"] = "x" * 2000

    resposta = criar_checkout(dados)

    assert resposta.status_code == 400
    assert not Pedido.objetos.por_unidade(unidade).exists()


@pytest.mark.django_db
def test_cupom_de_frete_preserva_desconto_e_area_de_entrega(carrinho, monkeypatch):
    unidade, dados = carrinho
    unidade.modo_frete = "por_distancia"
    unidade.faixas_distancia = [{"ate_km": "8", "valor": "19.99", "tempo_minutos": 39}]
    unidade.desconto_primeira_compra_automatico = True
    unidade.save()
    cupom = CupomPromocional.objetos.por_unidade(unidade).create(
        unidade=unidade, codigo="CHEGOU", frete_gratis=True
    )
    dados["cupom_codigo"] = "chegou"

    def cotar():
        return APIClient().post("/api/pedidos/cotar/", dados, format="json")

    assert cotar().status_code == 400
    dados.update(tipo_entrega="entrega", endereco=ENDERECO_ENTREGA)
    monkeypatch.setattr("pedidos.servicos.distancia_por_trajeto", lambda *_: 8001)
    assert cotar().status_code == 400
    monkeypatch.setattr("pedidos.servicos.distancia_por_trajeto", lambda *_: 7500)
    resumo = cotar().json()
    assert resumo["cupom_codigo"] == "CHEGOU"
    assert resumo["cupom_frete_gratis"] is True
    assert resumo["taxa_entrega"] == "0.00"
    assert resumo["desconto"] == "2.00"
    assert resumo["desconto_primeira_compra"]
    assert resumo["total"] == "18.00"
    assert criar_checkout(dados).json()["pagamento"]["valor"] == "18.00"
    assert Pedido.objetos.por_unidade(unidade).get().cupom_codigo_snapshot == "CHEGOU"
    cupom.ativo = False
    cupom.save()
    assert cotar().status_code == 400


@pytest.mark.django_db
def test_distancia_do_ifood_define_faixa_sem_repassar_cotacao(
    carrinho, monkeypatch, settings
):
    from pedidos import servicos_ifood
    from pedidos.ifood_sob_demanda import EntregaIfoodIndisponivel

    unidade, dados = carrinho
    unidade.modo_frete = "por_distancia"
    unidade.faixas_distancia = [
        {"ate_km": "1.50", "valor": "9.99", "tempo_minutos": 25}
    ]
    unidade.save()
    dados.update(tipo_entrega="entrega", endereco=ENDERECO_ENTREGA, distancia_km=0)
    monkeypatch.setattr(servicos_ifood, "_unidade_ifood", lambda: unidade.slug)
    local = Mock(return_value=(-19.93, -43.94, "MG"))
    monkeypatch.setattr(servicos_ifood, "coordenadas_de_entrega", local)
    cliente = Mock()
    cliente.cotar.return_value = Mock(distancia_metros=1094, valor=Decimal("12.99"))
    monkeypatch.setattr(servicos_ifood, "_cliente_ifood", lambda: cliente)

    def cotar():
        return APIClient().post("/api/pedidos/cotar/", dados, format="json")

    resposta = cotar()
    assert resposta.status_code == 200
    assert resposta.json()["taxa_entrega"] == "9.99"
    assert cotar().json()["total"] == "29.99"
    cliente.cotar.assert_called_once_with(latitude=-19.93, longitude=-43.94)
    cliente.solicitar_entrega.assert_not_called()
    dados["endereco"] = {**ENDERECO_ENTREGA, "numero": "101"}
    cliente.cotar.side_effect = EntregaIfoodIndisponivel("Entrega indisponível.")
    assert cotar().status_code == 503
    cliente.cotar.side_effect = None
    cliente.cotar.return_value.distancia_metros = 0
    assert cotar().status_code == 503
