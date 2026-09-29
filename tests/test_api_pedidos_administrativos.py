import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
from django.utils import timezone

from pedidos.models import (
    AdicionalItemPedido,
    EstadoPedido,
    EventoPedido,
    ItemPedido,
    Pedido,
    TipoEntrega,
)
from unidades.models import (
    PapelUsuarioUnidade,
    Unidade,
    VinculoUsuarioUnidade,
)

ROTA_CSRF = "/api/autenticacao/csrf/"
SENHA_TESTE = "senha-segura-exclusiva-dos-testes"


def _rota_fila(unidade: Unidade) -> str:
    return f"/api/administracao/unidades/{unidade.slug}/pedidos/"


def _rota_estado(unidade: Unidade, pedido: Pedido) -> str:
    return f"{_rota_fila(unidade)}{pedido.id}/estado/"


def _criar_operador(
    unidade: Unidade,
    *,
    papel: str = PapelUsuarioUnidade.ATENDENTE,
    vinculo_ativo: bool = True,
):
    usuario = get_user_model().objects.create_user(
        username=f"operador-{VinculoUsuarioUnidade.objects.count()}",
        password=SENHA_TESTE,
    )
    VinculoUsuarioUnidade.objects.create(
        usuario=usuario,
        unidade=unidade,
        papel=papel,
        ativo=vinculo_ativo,
    )
    return usuario


def _criar_pedido(
    unidade: Unidade,
    estado: str,
    *,
    numero: str | None = None,
    tipo_entrega: str = TipoEntrega.RETIRADA,
) -> Pedido:
    sequencia = Pedido.objetos.por_unidade(unidade).count() + 1
    endereco = (
        {
            "cep": "30110-000",
            "logradouro": "Rua da Bahia",
            "numero": "100",
            "complemento": "Sala 2",
            "bairro": "Centro",
            "cidade": "Belo Horizonte",
        }
        if tipo_entrega == TipoEntrega.ENTREGA
        else {}
    )
    pedido = Pedido.objetos.sem_escopo().create(
        unidade=unidade,
        numero=numero or f"{unidade.slug.upper()}-{sequencia:03d}",
        data_operacional=date(2026, 7, 14),
        estado=estado,
        tipo_entrega=tipo_entrega,
        cliente_nome="Maria Silva",
        cliente_telefone="+5531999999999",
        endereco=endereco,
        observacoes="Entregar na recepção",
        subtotal=Decimal("30.00"),
        desconto=Decimal("0.00"),
        taxa_entrega=Decimal("0.00"),
        total=Decimal("30.00"),
        tempo_estimado_min=20,
    )
    item = ItemPedido.objects.create(
        pedido=pedido,
        nome_snapshot="Pão de queijo recheado",
        preco_unitario_snapshot=Decimal("12.00"),
        quantidade=2,
        observacao="Sem cebola",
    )
    AdicionalItemPedido.objects.create(
        item=item,
        nome_snapshot="Queijo extra",
        acrescimo_preco_snapshot=Decimal("3.00"),
    )
    return pedido


def _cliente_autenticado(usuario) -> Client:
    cliente = Client(enforce_csrf_checks=True)
    cliente.force_login(usuario)
    return cliente


def _obter_token_csrf(cliente: Client) -> str:
    resposta = cliente.get(ROTA_CSRF)
    assert resposta.status_code == 200
    return cliente.cookies[settings.CSRF_COOKIE_NAME].value


@pytest.mark.django_db
def test_fila_e_mutacao_exigem_sessao_autenticada() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    pedido = _criar_pedido(unidade, EstadoPedido.CONFIRMADO)
    cliente = Client(enforce_csrf_checks=True)

    resposta_fila = cliente.get(_rota_fila(unidade))
    resposta_estado = cliente.patch(
        _rota_estado(unidade, pedido),
        data=json.dumps({"estado": EstadoPedido.EM_PREPARO}),
        content_type="application/json",
    )

    assert resposta_fila.status_code == 401
    assert resposta_estado.status_code == 401
    assert resposta_fila.json()["erro"]["codigo"] == "NAO_AUTENTICADO"
    assert resposta_estado.json()["erro"]["codigo"] == "NAO_AUTENTICADO"


@pytest.mark.django_db
def test_fila_padrao_isola_unidade_exibe_estados_ativos_e_respeita_fifo() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp")
    operador = _criar_operador(unidade_bh)
    confirmado = _criar_pedido(
        unidade_bh,
        EstadoPedido.CONFIRMADO,
        numero="BH-001",
        tipo_entrega=TipoEntrega.ENTREGA,
    )
    em_preparo = _criar_pedido(
        unidade_bh,
        EstadoPedido.EM_PREPARO,
        numero="BH-002",
    )
    pronto = _criar_pedido(unidade_bh, EstadoPedido.PRONTO, numero="BH-003")
    _criar_pedido(unidade_bh, EstadoPedido.CRIADO, numero="BH-004")
    _criar_pedido(unidade_bh, EstadoPedido.CONCLUIDO, numero="BH-005")
    _criar_pedido(unidade_bh, EstadoPedido.CANCELADO, numero="BH-006")
    _criar_pedido(unidade_sp, EstadoPedido.CONFIRMADO, numero="SP-001")
    agora = timezone.now()
    Pedido.objetos.sem_escopo().filter(id=confirmado.id).update(
        criado_em=agora - timedelta(minutes=3)
    )
    Pedido.objetos.sem_escopo().filter(id=em_preparo.id).update(
        criado_em=agora - timedelta(minutes=2)
    )
    Pedido.objetos.sem_escopo().filter(id=pronto.id).update(
        criado_em=agora - timedelta(minutes=1)
    )
    cliente = _cliente_autenticado(operador)

    resposta = cliente.get(_rota_fila(unidade_bh))

    assert resposta.status_code == 200
    assert "no-store" in resposta["Cache-Control"]
    corpo = resposta.json()
    assert corpo["unidade"] == {
        "id": unidade_bh.id,
        "nome": "Belô Café BH",
        "slug": "bh",
    }
    assert [pedido["numero"] for pedido in corpo["pedidos"]] == [
        "BH-001",
        "BH-002",
        "BH-003",
    ]
    cartao = corpo["pedidos"][0]
    assert cartao["id"] == confirmado.id
    assert cartao["estado"] == EstadoPedido.CONFIRMADO
    assert cartao["tipo_entrega"] == TipoEntrega.ENTREGA
    assert cartao["cliente"] == {
        "nome": "Maria Silva",
        "telefone": "+5531999999999",
    }
    assert cartao["endereco"]["logradouro"] == "Rua da Bahia"
    assert cartao["observacoes"] == "Entregar na recepção"
    assert cartao["valores"] == {
        "subtotal": "30.00",
        "desconto": "0.00",
        "taxa_entrega": "0.00",
        "total": "30.00",
    }
    assert cartao["tempo_estimado_min"] == 20
    assert cartao["criado_em"]
    assert cartao["atualizado_em"]
    assert cartao["itens"] == [
        {
            "id": confirmado.itens.get().id,
            "nome": "Pão de queijo recheado",
            "preco_unitario": "12.00",
            "quantidade": 2,
            "observacao": "Sem cebola",
            "adicionais": [
                {
                    "id": confirmado.itens.get().adicionais.get().id,
                    "nome": "Queijo extra",
                    "acrescimo_preco": "3.00",
                }
            ],
        }
    ]


@pytest.mark.django_db
def test_filtro_da_fila_aceita_estado_valido_e_recusa_estado_desconhecido() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    operador = _criar_operador(unidade)
    criado = _criar_pedido(unidade, EstadoPedido.CRIADO, numero="BH-001")
    _criar_pedido(unidade, EstadoPedido.CONFIRMADO, numero="BH-002")
    cliente = _cliente_autenticado(operador)

    resposta_criados = cliente.get(
        _rota_fila(unidade),
        {"estado": EstadoPedido.CRIADO},
    )
    resposta_invalida = cliente.get(
        _rota_fila(unidade),
        {"estado": "aguardando_pagamento"},
    )
    resposta_historica = cliente.get(
        _rota_fila(unidade),
        {"estado": EstadoPedido.CONCLUIDO},
    )

    assert resposta_criados.status_code == 200
    assert [pedido["id"] for pedido in resposta_criados.json()["pedidos"]] == [
        criado.id
    ]
    assert resposta_invalida.status_code == 400
    assert resposta_invalida.json()["erro"]["codigo"] == "VALIDACAO"
    assert "estado" in resposta_invalida.json()["erro"]["campos"]
    assert resposta_historica.status_code == 400
    assert "estado" in resposta_historica.json()["erro"]["campos"]


@pytest.mark.django_db
def test_fila_revalida_vinculo_ativo_e_disponibilidade_da_unidade() -> None:
    unidade_sem_acesso = Unidade.objects.create(nome="Belô Café SP", slug="sp")
    unidade_inativa = Unidade.objects.create(
        nome="Belô Café Inativa",
        slug="inativa",
        ativo=False,
    )
    unidade_do_operador = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    operador = _criar_operador(unidade_do_operador)
    operador_vinculo_inativo = _criar_operador(
        unidade_sem_acesso,
        vinculo_ativo=False,
    )

    resposta_sem_acesso = _cliente_autenticado(operador).get(
        _rota_fila(unidade_sem_acesso)
    )
    resposta_vinculo_inativo = _cliente_autenticado(operador_vinculo_inativo).get(
        _rota_fila(unidade_sem_acesso)
    )
    resposta_unidade_inativa = _cliente_autenticado(operador).get(
        _rota_fila(unidade_inativa)
    )

    assert resposta_sem_acesso.status_code == 403
    assert resposta_vinculo_inativo.status_code == 403
    assert resposta_sem_acesso.json()["erro"]["codigo"] == "SEM_PERMISSAO"
    assert resposta_vinculo_inativo.json()["erro"]["codigo"] == "SEM_PERMISSAO"
    assert resposta_unidade_inativa.status_code == 404
    assert resposta_unidade_inativa.json()["erro"]["codigo"] == "NAO_ENCONTRADO"


@pytest.mark.django_db
def test_mutacao_de_estado_exige_csrf() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    pedido = _criar_pedido(unidade, EstadoPedido.CONFIRMADO)
    operador = _criar_operador(unidade)
    cliente = _cliente_autenticado(operador)

    resposta = cliente.patch(
        _rota_estado(unidade, pedido),
        data=json.dumps({"estado": EstadoPedido.EM_PREPARO}),
        content_type="application/json",
    )

    assert resposta.status_code == 403
    assert resposta.json()["erro"]["codigo"] == "CSRF_INVALIDO"
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONFIRMADO


@pytest.mark.django_db
def test_atendente_avanca_estado_pela_api_e_evento_identifica_o_ator() -> None:
    unidade = Unidade.objects.create(
        nome="Belô Café BH", slug="bh", impressao_automatica=False
    )
    pedido = _criar_pedido(unidade, EstadoPedido.CONFIRMADO)
    atendente = _criar_operador(unidade)
    cliente = _cliente_autenticado(atendente)
    token_csrf = _obter_token_csrf(cliente)

    resposta = cliente.patch(
        _rota_estado(unidade, pedido),
        data=json.dumps({"estado": EstadoPedido.EM_PREPARO}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_csrf,
    )

    assert resposta.status_code == 200
    assert "no-store" in resposta["Cache-Control"]
    assert resposta.json()["id"] == pedido.id
    assert resposta.json()["estado"] == EstadoPedido.EM_PREPARO
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.EM_PREPARO
    evento = EventoPedido.objects.get(pedido=pedido)
    assert evento.tipo == "estado_alterado"
    assert evento.de_estado == EstadoPedido.CONFIRMADO
    assert evento.para_estado == EstadoPedido.EM_PREPARO
    assert evento.ator == atendente


@pytest.mark.django_db
def test_mutacao_nao_revela_nem_altera_pedido_de_outra_unidade() -> None:
    unidade_bh = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    unidade_sp = Unidade.objects.create(nome="Belô Café SP", slug="sp")
    pedido_sp = _criar_pedido(unidade_sp, EstadoPedido.CONFIRMADO)
    atendente_bh = _criar_operador(unidade_bh)
    cliente = _cliente_autenticado(atendente_bh)
    token_csrf = _obter_token_csrf(cliente)

    resposta = cliente.patch(
        _rota_estado(unidade_bh, pedido_sp),
        data=json.dumps({"estado": EstadoPedido.EM_PREPARO}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_csrf,
    )

    assert resposta.status_code == 404
    assert resposta.json() == {
        "erro": {
            "codigo": "NAO_ENCONTRADO",
            "mensagem": "Recurso não encontrado.",
        }
    }
    pedido_sp.refresh_from_db()
    assert pedido_sp.estado == EstadoPedido.CONFIRMADO
    assert pedido_sp.eventos.count() == 0


@pytest.mark.django_db
def test_painel_nao_confirma_manualmente_pedido_criado() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    pedido = _criar_pedido(unidade, EstadoPedido.CRIADO)
    gerente = _criar_operador(
        unidade,
        papel=PapelUsuarioUnidade.GERENTE_UNIDADE,
    )
    cliente = _cliente_autenticado(gerente)
    token_csrf = _obter_token_csrf(cliente)

    resposta = cliente.patch(
        _rota_estado(unidade, pedido),
        data=json.dumps({"estado": EstadoPedido.CONFIRMADO}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_csrf,
    )

    assert resposta.status_code == 409
    assert resposta.json() == {
        "erro": {
            "codigo": "TRANSICAO_INVALIDA",
            "mensagem": "Transição de estado não permitida.",
        }
    }
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CRIADO
    assert pedido.eventos.count() == 0


@pytest.mark.django_db
def test_cancelamento_exige_gerente_e_motivo() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    pedido = _criar_pedido(unidade, EstadoPedido.CRIADO)
    atendente = _criar_operador(unidade)
    gerente = _criar_operador(
        unidade,
        papel=PapelUsuarioUnidade.GERENTE_UNIDADE,
    )
    cliente_atendente = _cliente_autenticado(atendente)
    token_atendente = _obter_token_csrf(cliente_atendente)
    cliente_gerente = _cliente_autenticado(gerente)
    token_gerente = _obter_token_csrf(cliente_gerente)

    resposta_atendente = cliente_atendente.patch(
        _rota_estado(unidade, pedido),
        data=json.dumps(
            {"estado": EstadoPedido.CANCELADO, "motivo": "Cliente desistiu"}
        ),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_atendente,
    )
    resposta_sem_motivo = cliente_gerente.patch(
        _rota_estado(unidade, pedido),
        data=json.dumps({"estado": EstadoPedido.CANCELADO}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_gerente,
    )
    resposta_gerente = cliente_gerente.patch(
        _rota_estado(unidade, pedido),
        data=json.dumps(
            {"estado": EstadoPedido.CANCELADO, "motivo": "  Cliente desistiu  "}
        ),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_gerente,
    )

    assert resposta_atendente.status_code == 403
    assert resposta_atendente.json()["erro"]["codigo"] == "SEM_PERMISSAO"
    assert resposta_sem_motivo.status_code == 400
    assert resposta_sem_motivo.json()["erro"]["codigo"] == "VALIDACAO"
    assert "motivo" in resposta_sem_motivo.json()["erro"]["campos"]
    assert resposta_gerente.status_code == 200
    assert resposta_gerente.json()["estado"] == EstadoPedido.CANCELADO
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CANCELADO
    evento = EventoPedido.objects.get(pedido=pedido)
    assert evento.tipo == "pedido_cancelado"
    assert evento.ator == gerente
    assert evento.detalhes == {"motivo": "Cliente desistiu"}


@pytest.mark.django_db
def test_cancelamento_de_pedido_confirmado_aguarda_integracao_online() -> None:
    unidade = Unidade.objects.create(nome="Belô Café BH", slug="bh")
    pedido = _criar_pedido(unidade, EstadoPedido.CONFIRMADO)
    gerente = _criar_operador(
        unidade,
        papel=PapelUsuarioUnidade.GERENTE_UNIDADE,
    )
    cliente = _cliente_autenticado(gerente)
    token_csrf = _obter_token_csrf(cliente)

    resposta = cliente.patch(
        _rota_estado(unidade, pedido),
        data=json.dumps(
            {"estado": EstadoPedido.CANCELADO, "motivo": "Problema operacional"}
        ),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token_csrf,
    )

    assert resposta.status_code == 409
    assert resposta.json()["erro"]["codigo"] == "TRANSICAO_INVALIDA"
    pedido.refresh_from_db()
    assert pedido.estado == EstadoPedido.CONFIRMADO
    assert pedido.eventos.count() == 0
