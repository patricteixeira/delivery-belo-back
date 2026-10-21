"""Fixtures compartilhadas pelos testes do bot de WhatsApp.

Os testes usam `pytest_plugins = ["tests.apoio_whatsapp"]`. O arquivo não começa com
`test_`, então o pytest não o coleta como testes.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.core.cache import cache

from cardapio.models import Categoria, Produto
from mensagens.canal import MensagemEntrada
from unidades.models import Unidade

TODOS_OS_DIAS = [
    {"dia_semana": dia, "abre": "08:00", "fecha": "22:00"} for dia in range(7)
]
ENDERECO_BH = {
    "cep": "30130-174",
    "logradouro": "Rua Sergipe",
    "numero": "1329",
    "bairro": "Savassi",
    "cidade": "Belo Horizonte",
    "complemento": "",
}


class Relogio:
    """Relógio controlável: o que `timezone.now()` devolve durante o teste."""

    def __init__(self, agora: datetime):
        self.agora = agora

    def avancar(self, **intervalo) -> datetime:
        self.agora += timedelta(**intervalo)
        return self.agora


@pytest.fixture
def relogio(monkeypatch) -> Relogio:
    # Sexta-feira, 25/09/2026, 12h em Belo Horizonte.
    relogio = Relogio(datetime(2026, 9, 25, 15, tzinfo=UTC))
    monkeypatch.setattr("django.utils.timezone.now", lambda: relogio.agora)
    return relogio


@pytest.fixture
def bh_whatsapp(relogio) -> Unidade:
    cache.clear()
    unidade = Unidade.objects.create(
        nome="Belô Café Savassi",
        slug="bh",
        numero_whatsapp="+5531990971329",
        horarios_funcionamento=TODOS_OS_DIAS,
        endereco=ENDERECO_BH,
    )
    categoria = Categoria.objetos.por_unidade(unidade).create(
        unidade=unidade, nome="Café"
    )
    Produto.objetos.por_unidade(unidade).create(
        unidade=unidade, categoria=categoria, nome="Espresso", preco=Decimal("10.00")
    )
    return unidade


def entrada(
    numero: str = "+5531999990001",
    texto: str = "boa tarde",
    *,
    identificador: str | None = None,
    eco: bool = False,
    momento: datetime | None = None,
) -> MensagemEntrada:
    from django.utils import timezone

    return MensagemEntrada(
        identificador=identificador or f"wamid.{uuid4().hex}",
        numero_cliente=numero,
        texto=texto,
        recebida_em=momento or timezone.now(),
        eco=eco,
    )
