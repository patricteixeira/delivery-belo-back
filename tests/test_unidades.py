from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from unidades.models import (
    ModoFrete,
    PapelUsuarioUnidade,
    Unidade,
    VinculoUsuarioUnidade,
)


@pytest.mark.django_db
def test_unidade_guarda_sua_propria_configuracao_de_atendimento() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café Savassi",
        slug="savassi",
        aceita_retirada=True,
        aceita_entrega=True,
        modo_frete=ModoFrete.FIXO,
        valor_frete=Decimal("8.50"),
        tempo_estimado_retirada_min=20,
        tempo_estimado_entrega_min=45,
        identificador_whatsapp="identificador-savassi",
    )

    assert unidade.ativo is True
    assert unidade.fuso_horario == "America/Sao_Paulo"
    assert unidade.valor_frete == Decimal("8.50")
    assert unidade.faixas_frete == []
    assert unidade.identificador_whatsapp == "identificador-savassi"
    assert unidade.criado_em is not None
    assert unidade.atualizado_em is not None


@pytest.mark.django_db
def test_usuario_pode_ter_papel_especifico_em_uma_unidade() -> None:
    usuario = get_user_model().objects.create_user(username="maria")
    unidade = Unidade.objects.create(nome="Belô Café Pinheiros", slug="pinheiros")

    vinculo = VinculoUsuarioUnidade.objects.create(
        usuario=usuario,
        unidade=unidade,
        papel=PapelUsuarioUnidade.GERENTE_UNIDADE,
    )

    assert vinculo.ativo is True
    assert vinculo.papel == "gerente_unidade"
    assert usuario.vinculos_unidades.get() == vinculo


@pytest.mark.django_db
def test_usuario_nao_pode_repetir_vinculo_com_a_mesma_unidade() -> None:
    usuario = get_user_model().objects.create_user(username="joao")
    unidade = Unidade.objects.create(nome="Belô Café Lourdes", slug="lourdes")
    VinculoUsuarioUnidade.objects.create(
        usuario=usuario,
        unidade=unidade,
        papel=PapelUsuarioUnidade.ATENDENTE,
    )

    with pytest.raises(IntegrityError), transaction.atomic():
        VinculoUsuarioUnidade.objects.create(
            usuario=usuario,
            unidade=unidade,
            papel=PapelUsuarioUnidade.ADMIN_GERAL,
        )


@pytest.mark.django_db
def test_unidade_nasce_sem_expediente_e_sem_endereco() -> None:
    unidade = Unidade.objects.create(nome="Belô Café Nova", slug="nova-sem-perfil")

    unidade.refresh_from_db()

    assert unidade.horarios_funcionamento == []
    assert unidade.endereco == {}


@pytest.mark.django_db
def test_unidade_persiste_expediente_e_endereco() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café Perfil",
        slug="perfil-persistencia",
        horarios_funcionamento=[{"dia_semana": 0, "abre": "08:00", "fecha": "22:00"}],
        endereco={
            "cep": "30140-071",
            "logradouro": "Rua Antônio de Albuquerque",
            "numero": "123",
            "bairro": "Savassi",
            "cidade": "Belo Horizonte",
            "complemento": "",
        },
    )

    unidade.refresh_from_db()

    assert unidade.horarios_funcionamento[0]["abre"] == "08:00"
    assert unidade.endereco["bairro"] == "Savassi"
