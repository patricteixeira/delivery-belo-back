import json
from decimal import Decimal

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client

from unidades.models import (
    ModoFrete,
    PapelUsuarioUnidade,
    Unidade,
    VinculoUsuarioUnidade,
)

ROTA_CSRF = "/api/autenticacao/csrf/"
SENHA_TESTE = "senha-segura-exclusiva-dos-testes"


def _rota_configuracao(unidade: Unidade) -> str:
    return f"/api/administracao/unidades/{unidade.slug}/configuracao-entrega/"


def _criar_operador(unidade: Unidade, papel: str):
    usuario = get_user_model().objects.create_user(
        username=f"operador-entrega-{VinculoUsuarioUnidade.objects.count()}",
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


@pytest.mark.django_db
def test_gerente_mantem_tabela_de_trajeto_com_entrega_gratis():
    unidade = Unidade.objects.create(nome="Belô BH", slug="bh-frete-trajeto")
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    cliente = _cliente_autenticado(gerente)
    token = _obter_token_csrf(cliente)
    tabela = [
        {"ate_km": "1.00", "valor": "7.99", "tempo_minutos": 23},
        {"ate_km": "2.00", "valor": "9.99", "tempo_minutos": 27},
    ]
    resposta = cliente.patch(
        _rota_configuracao(unidade),
        data=json.dumps(
            {
                "modo_frete": "por_distancia",
                "faixas_distancia": tabela,
                "frete_gratis_distancia": True,
            }
        ),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert resposta.status_code == 200
    assert resposta.json()["faixas_distancia"] == tabela
    assert resposta.json()["frete_gratis_distancia"] is True
    assert cliente.get(_rota_configuracao(unidade)).json()["faixas_distancia"] == tabela


@pytest.mark.django_db
def test_gerente_cria_pausa_e_lista_cupons_promocionais_da_unidade():
    unidade = Unidade.objects.create(nome="Belô BH", slug="bh-cupons")
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    cliente = _cliente_autenticado(gerente)
    token = _obter_token_csrf(cliente)
    rota = f"/api/administracao/unidades/{unidade.slug}/cupons/"
    dados = {"codigo": " brunch15 ", "percentual": 15}

    def enviar(metodo, destino, campos):
        return getattr(cliente, metodo)(
            destino,
            data=json.dumps(campos),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    resposta = enviar("post", rota, dados)
    assert resposta.status_code == 201
    cupom = resposta.json()
    assert cupom["codigo"] == "BRUNCH15"
    assert cupom["ativo"] is True
    assert enviar("post", rota, dados).status_code == 400
    alteracoes = {"ativo": False, "percentual": 20, "codigo": "brunch20"}
    assert enviar("patch", f"{rota}{cupom['id']}/", alteracoes).status_code == 200
    assert cliente.get(rota).json() == [
        {"id": cupom["id"], "ativo": False, "percentual": 20, "codigo": "BRUNCH20"}
    ]


@pytest.mark.django_db
def test_gerente_configura_codigo_de_primeira_compra():
    unidade = Unidade.objects.create(nome="Belô BH", slug="bh-cupom")
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    cliente = _cliente_autenticado(gerente)
    token = _obter_token_csrf(cliente)
    rota = f"/api/administracao/unidades/{unidade.slug}/cupom-primeira-compra/"
    resposta = cliente.patch(
        rota,
        data='{"codigo":" belo10 "}',
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert resposta.status_code == 200
    assert cliente.get(rota).json() == {"codigo": "BELO10", "percentual": 10}


@pytest.mark.django_db
def test_configuracao_entrega_exige_gerente_ou_administrador_da_unidade() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-entrega")
    atendente = _criar_operador(unidade, PapelUsuarioUnidade.ATENDENTE)

    resposta_sem_sessao = Client().get(_rota_configuracao(unidade))
    resposta_atendente = _cliente_autenticado(atendente).get(
        _rota_configuracao(unidade)
    )

    assert resposta_sem_sessao.status_code == 401
    assert resposta_sem_sessao.json()["erro"]["codigo"] == "NAO_AUTENTICADO"
    assert resposta_atendente.status_code == 403
    assert resposta_atendente.json()["erro"]["codigo"] == "SEM_PERMISSAO"


@pytest.mark.django_db
def test_gerente_consulta_configuracao_atual_sem_expor_dados_internos() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh-configuracao",
        identificador_whatsapp="nao-expor",
        aceita_retirada=True,
        aceita_entrega=True,
        modo_frete=ModoFrete.FIXO,
        valor_frete=Decimal("9.50"),
        faixas_frete=[],
        tempo_estimado_retirada_min=15,
        tempo_estimado_entrega_min=45,
    )
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)

    resposta = _cliente_autenticado(gerente).get(_rota_configuracao(unidade))

    assert resposta.status_code == 200
    assert "no-store" in resposta["Cache-Control"]
    assert resposta.json() == {
        "aceita_retirada": True,
        "aceita_entrega": True,
        "modo_frete": "fixo",
        "valor_frete": "9.50",
        "faixas_frete": [],
        "tempo_estimado_retirada_min": 15,
        "tempo_estimado_entrega_min": 45,
    }


@pytest.mark.django_db
def test_gerente_altera_configuracao_com_csrf_e_normaliza_faixas() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh-alteracao")
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    cliente = _cliente_autenticado(gerente)
    payload = {
        "aceita_retirada": True,
        "aceita_entrega": True,
        "modo_frete": "por_faixa",
        "valor_frete": "0.00",
        "faixas_frete": [
            {"ate_subtotal": "100.00", "valor": "4.00"},
            {"ate_subtotal": "50.00", "valor": "8.00"},
        ],
        "tempo_estimado_retirada_min": 20,
        "tempo_estimado_entrega_min": 50,
    }

    resposta_sem_csrf = cliente.patch(
        _rota_configuracao(unidade),
        data=json.dumps(payload),
        content_type="application/json",
    )
    token_csrf = _obter_token_csrf(cliente)
    resposta = cliente.patch(
        _rota_configuracao(unidade),
        data=json.dumps(payload),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_csrf,
    )

    assert resposta_sem_csrf.status_code == 403
    assert resposta_sem_csrf.json()["erro"]["codigo"] == "CSRF_INVALIDO"
    assert resposta.status_code == 200
    assert "no-store" in resposta["Cache-Control"]
    assert resposta.json()["faixas_frete"] == [
        {"ate_subtotal": "50.00", "valor": "8.00"},
        {"ate_subtotal": "100.00", "valor": "4.00"},
    ]

    unidade.refresh_from_db()
    assert unidade.modo_frete == ModoFrete.POR_FAIXA
    assert unidade.valor_frete == Decimal("0.00")
    assert unidade.faixas_frete == resposta.json()["faixas_frete"]
    assert unidade.tempo_estimado_entrega_min == 50


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("payload", "campo"),
    [
        (
            {
                "modo_frete": "gratis",
                "valor_frete": "2.00",
                "faixas_frete": [],
            },
            "valor_frete",
        ),
        (
            {
                "modo_frete": "fixo",
                "valor_frete": "8.00",
                "faixas_frete": [{"ate_subtotal": "50.00", "valor": "4.00"}],
            },
            "faixas_frete",
        ),
        (
            {
                "modo_frete": "por_faixa",
                "valor_frete": "0.00",
                "faixas_frete": [],
            },
            "faixas_frete",
        ),
        (
            {
                "modo_frete": "por_faixa",
                "valor_frete": "0.00",
                "faixas_frete": [
                    {"ate_subtotal": "50.00", "valor": "8.00"},
                    {"ate_subtotal": "50.00", "valor": "4.00"},
                ],
            },
            "faixas_frete",
        ),
    ],
)
def test_configuracao_incoerente_e_recusada_sem_alteracao_parcial(
    payload: dict,
    campo: str,
) -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH",
        slug=f"bh-invalida-{campo}",
        modo_frete=ModoFrete.FIXO,
        valor_frete=Decimal("7.00"),
    )
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.ADMIN_GERAL)
    cliente = _cliente_autenticado(gerente)
    token_csrf = _obter_token_csrf(cliente)

    resposta = cliente.patch(
        _rota_configuracao(unidade),
        data=json.dumps(payload),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_csrf,
    )

    assert resposta.status_code == 400
    assert resposta.json()["erro"]["codigo"] == "VALIDACAO"
    assert campo in resposta.json()["erro"]["campos"]
    unidade.refresh_from_db()
    assert unidade.modo_frete == ModoFrete.FIXO
    assert unidade.valor_frete == Decimal("7.00")


@pytest.mark.django_db
def test_gerente_cria_edita_e_pausa_cupom_de_frete():
    unidade = Unidade.objects.create(nome="Belô", slug="bh-frete")
    gerente = _criar_operador(unidade, PapelUsuarioUnidade.GERENTE_UNIDADE)
    cliente = _cliente_autenticado(gerente)
    token = _obter_token_csrf(cliente)
    rota = f"/api/administracao/unidades/{unidade.slug}/cupons/"

    def enviar(metodo, destino, **dados):
        return metodo(
            destino,
            data=json.dumps(dados),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    dados = {"codigo": "entrega", "frete_gratis": True}
    assert enviar(cliente.post, rota, **dados, percentual=15).status_code == 400
    assert enviar(cliente.post, rota, codigo="INCERTO").status_code == 400
    resposta = enviar(cliente.post, rota, **dados)
    assert resposta.status_code == 201
    cupom = resposta.json()
    assert cupom["frete_gratis"] is True
    assert cupom["percentual"] is None
    assert cupom["codigo"] == "ENTREGA"
    destino = f"{rota}{cupom['id']}/"
    assert enviar(cliente.patch, destino, ativo=False).status_code == 200
    assert cliente.get(rota).json() == [{**cupom, "ativo": False}]
    alterado = enviar(cliente.patch, destino, percentual=10)
    assert alterado.json()["percentual"] == 10
    assert enviar(cliente.patch, destino, frete_gratis=True).json()["frete_gratis"]
