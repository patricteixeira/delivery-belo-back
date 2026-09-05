import hashlib
import hmac
import json
from decimal import Decimal

import pytest
from django.test import override_settings

from pagamentos.gateway import (
    EstadoCobranca,
    GatewayPixFalso,
    GatewayPixIndisponivel,
    obter_gateway,
)


@pytest.mark.django_db
def test_cria_cobranca_com_identificador_e_copia_e_cola() -> None:
    gateway = GatewayPixFalso()

    cobranca = gateway.criar_cobranca(
        valor=Decimal("50.00"),
        referencia="BH-001",
        expira_em_segundos=1800,
    )

    assert cobranca.identificador_gateway
    assert cobranca.codigo_copia_e_cola.startswith("00020126")
    assert gateway.consultar(cobranca.identificador_gateway) == EstadoCobranca.PENDENTE


@pytest.mark.django_db
def test_aprovar_muda_o_que_a_consulta_devolve() -> None:
    gateway = GatewayPixFalso()
    cobranca = gateway.criar_cobranca(
        valor=Decimal("50.00"),
        referencia="BH-002",
        expira_em_segundos=1800,
    )

    gateway.aprovar(cobranca.identificador_gateway)

    assert gateway.consultar(cobranca.identificador_gateway) == EstadoCobranca.APROVADA


@pytest.mark.django_db
def test_expirar_muda_o_que_a_consulta_devolve() -> None:
    gateway = GatewayPixFalso()
    cobranca = gateway.criar_cobranca(
        valor=Decimal("50.00"),
        referencia="BH-003",
        expira_em_segundos=1800,
    )

    gateway.expirar(cobranca.identificador_gateway)

    assert gateway.consultar(cobranca.identificador_gateway) == EstadoCobranca.EXPIRADA


@pytest.mark.django_db
@override_settings(SEGREDO_WEBHOOK_PAGAMENTOS="segredo-de-teste")
def test_assinatura_valida_e_reconhecida() -> None:
    gateway = GatewayPixFalso()
    corpo = json.dumps({"identificador": "abc"}).encode()
    assinatura = hmac.new(b"segredo-de-teste", corpo, hashlib.sha256).hexdigest()

    assert gateway.verificar_assinatura(corpo, {"X-Assinatura": assinatura}) is True


@pytest.mark.django_db
@override_settings(SEGREDO_WEBHOOK_PAGAMENTOS="segredo-de-teste")
def test_assinatura_invalida_e_recusada() -> None:
    gateway = GatewayPixFalso()

    assert gateway.verificar_assinatura(b"{}", {"X-Assinatura": "errada"}) is False
    assert gateway.verificar_assinatura(b"{}", {}) is False


@override_settings(GATEWAY_PIX="falso")
def test_seletor_devolve_o_falso_quando_configurado() -> None:
    assert isinstance(obter_gateway(), GatewayPixFalso)


@override_settings(GATEWAY_PIX="")
def test_seletor_recusa_ausencia_de_provedor() -> None:
    with pytest.raises(GatewayPixIndisponivel, match="GATEWAY_PIX"):
        obter_gateway()


@override_settings(PERMITIR_GATEWAY_PIX_FALSO=False, GATEWAY_PIX="falso")
def test_seletor_recusa_gateway_falso_fora_de_desenvolvimento_e_teste():
    with pytest.raises(GatewayPixIndisponivel, match="GATEWAY_PIX"):
        obter_gateway()


@override_settings(SEGREDO_WEBHOOK_PAGAMENTOS="")
def test_seletor_recusa_segredo_de_assinatura_vazio():
    with pytest.raises(GatewayPixIndisponivel, match="SEGREDO_WEBHOOK"):
        obter_gateway()
