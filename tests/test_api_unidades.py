from decimal import Decimal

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
