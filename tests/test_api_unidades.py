from decimal import Decimal
from unittest.mock import patch

import pytest
from django.test import Client

from unidades.models import ModoFrete, Unidade


@pytest.mark.django_db
def test_informacoes_publicas_expoem_somente_configuracao_de_atendimento() -> None:
    Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh-informacoes",
        identificador_whatsapp="identificador-interno",
        aceita_retirada=True,
        aceita_entrega=True,
        modo_frete=ModoFrete.POR_FAIXA,
        valor_frete=Decimal("0.00"),
        faixas_frete=[
            {"ate_subtotal": "50.00", "valor": "8.00"},
            {"ate_subtotal": "100.00", "valor": "4.00"},
        ],
        tempo_estimado_retirada_min=15,
        tempo_estimado_entrega_min=45,
    )

    resposta = Client().get("/api/unidades/bh-informacoes/informacoes/")

    assert resposta.status_code == 200
    assert resposta.json() == {
        "nome": "Belô Café BH",
        "slug": "bh-informacoes",
        "endereco": {},
        "horarios_funcionamento": [],
        "aberto_agora": False,
        "estado_cardapio": "fechado",
        "atendimento": {
            "aceita_retirada": True,
            "aceita_entrega": True,
            "tempo_estimado_retirada_min": 15,
            "tempo_estimado_entrega_min": 45,
        },
        "frete": {
            "modo": "por_faixa",
            "valor": "0.00",
            "faixas": [
                {"ate_subtotal": "50.00", "valor": "8.00"},
                {"ate_subtotal": "100.00", "valor": "4.00"},
            ],
        },
    }


@pytest.mark.django_db
@pytest.mark.parametrize("slug", ["inexistente", "unidade-inativa"])
def test_informacoes_publicas_nao_revelam_unidade_inexistente_ou_inativa(
    slug: str,
) -> None:
    Unidade.objects.create(
        nome="Belô Café Inativa",
        slug="unidade-inativa",
        ativo=False,
    )

    resposta = Client().get(f"/api/unidades/{slug}/informacoes/")

    assert resposta.status_code == 404
    assert resposta.json() == {
        "erro": {
            "codigo": "NAO_ENCONTRADO",
            "mensagem": "Recurso não encontrado.",
        }
    }


EXPEDIENTE = [
    {"dia_semana": dia, "abre": "08:00", "fecha": "22:00"} for dia in range(7)
]
ENDERECO = {
    "cep": "30140-071",
    "logradouro": "Rua Antônio de Albuquerque",
    "numero": "123",
    "bairro": "Savassi",
    "cidade": "Belo Horizonte",
    "complemento": "",
}


@pytest.mark.django_db
def test_informacoes_publicas_expoem_expediente_endereco_e_estado() -> None:
    Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh-com-perfil",
        horarios_funcionamento=EXPEDIENTE,
        endereco=ENDERECO,
    )

    with patch("unidades.servicos.calcular_aberto_agora", return_value=True):
        resposta = Client().get("/api/unidades/bh-com-perfil/informacoes/")

    corpo = resposta.json()

    assert resposta.status_code == 200
    assert corpo["endereco"] == ENDERECO
    assert corpo["horarios_funcionamento"] == EXPEDIENTE
    assert corpo["aberto_agora"] is True


@pytest.mark.django_db
def test_informacoes_publicas_nao_expoem_o_fuso_horario() -> None:
    """O cliente recebe o resultado do cálculo, nunca os insumos."""
    Unidade.objects.create(nome="Belô Café BH", slug="bh-sem-fuso")

    corpo = Client().get("/api/unidades/bh-sem-fuso/informacoes/").json()

    assert "fuso_horario" not in corpo


@pytest.mark.django_db
def test_listagem_publica_devolve_unidades_ativas_ordenadas() -> None:
    Unidade.objects.create(
        nome="Belô Café Savassi",
        slug="bh-lista",
        horarios_funcionamento=EXPEDIENTE,
        endereco=ENDERECO,
    )
    Unidade.objects.create(nome="Belô Café Jardins", slug="sp-lista")
    Unidade.objects.create(nome="Belô Café Fechada", slug="inativa-lista", ativo=False)

    with patch("unidades.servicos.calcular_aberto_agora", return_value=False):
        resposta = Client().get("/api/unidades/")

    corpo = resposta.json()

    assert resposta.status_code == 200
    assert [unidade["slug"] for unidade in corpo["unidades"]] == [
        "sp-lista",
        "bh-lista",
    ]
    assert corpo["unidades"][1]["endereco"] == ENDERECO
    assert corpo["unidades"][1]["horarios_funcionamento"] == EXPEDIENTE
    assert corpo["unidades"][0]["aberto_agora"] is False


@pytest.mark.django_db
def test_listagem_publica_nao_expoe_dados_internos() -> None:
    Unidade.objects.create(
        nome="Belô Café BH",
        slug="bh-sem-interno",
        identificador_whatsapp="nao-expor",
    )

    corpo = Client().get("/api/unidades/").json()

    assert set(corpo["unidades"][0]) == {
        "nome",
        "slug",
        "endereco",
        "horarios_funcionamento",
        "aberto_agora",
        "estado_cardapio",
    }


@pytest.mark.django_db
def test_listagem_publica_vazia_quando_nao_ha_unidade_ativa() -> None:
    assert Client().get("/api/unidades/").json() == {"unidades": []}
