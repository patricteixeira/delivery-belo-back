"""Prova local por HTTP, Redis e worker; cria e remove apenas suas próprias fixtures.

Execute dentro da API com o worker e o beat ativos:
docker compose exec -T api python scripts/validar_pagamentos_locais.py
"""
# ruff: noqa: E402

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.desenvolvimento")
import django

django.setup()
import hashlib
import hmac
import json
import time
import uuid
from datetime import timedelta
from decimal import Decimal
from urllib.request import Request, urlopen

from django.conf import settings
from django.utils import timezone

from cardapio.models import Categoria, Produto
from contas.models import Usuario
from execucao.models import TarefaMorta
from pagamentos.gateway import GatewayPixFalso
from pagamentos.models import CobrancaFalsa, Pagamento
from pagamentos.tarefas import (
    executar_estorno,
    expirar_pagamentos_pendentes,
    processar_evento_pagamento,
)
from pedidos.models import ComandaImpressao, EstacaoImpressao, Pedido, SequenciaPedido
from pedidos.servicos import transicionar_pedido
from pedidos.servicos_impressao import (
    autorizar_envio_comanda,
    registrar_disparo_comanda,
    reservar_comanda,
)
from unidades.models import Unidade, VinculoUsuarioUnidade

if not settings.PERMITIR_GATEWAY_PIX_FALSO:
    raise RuntimeError("Esta validação é exclusiva do gateway falso local.")

sufixo = uuid.uuid4().hex[:10]
unidade = None
ator = None
identificadores = []
tarefas = []


def aguardar(condicao, limite=45):
    prazo = time.monotonic() + limite
    while time.monotonic() < prazo:
        if condicao():
            return
        time.sleep(0.5)
    raise AssertionError("Tempo excedido aguardando efeito do worker")


def requisitar(caminho, dados=None, assinatura=False):
    corpo = json.dumps(dados).encode() if dados is not None else None
    cabecalhos = {"Content-Type": "application/json"}
    if assinatura:
        cabecalhos["X-Assinatura"] = hmac.new(
            settings.SEGREDO_WEBHOOK_PAGAMENTOS.encode(), corpo, hashlib.sha256
        ).hexdigest()
    with urlopen(
        Request("http://127.0.0.1:8000" + caminho, data=corpo, headers=cabecalhos),
        timeout=10,
    ) as resposta:
        return resposta.status, json.loads(resposta.read())


try:
    unidade = Unidade.objects.create(
        nome="Validacao tecnica temporaria",
        slug="qa-pix-" + sufixo,
        horarios_funcionamento=[
            {"dia_semana": dia, "abre": "00:00", "fecha": "23:59"} for dia in range(7)
        ],
    )
    categoria = Categoria.objetos.por_unidade(unidade).create(
        unidade=unidade, nome="Validacao"
    )
    produto = Produto.objetos.por_unidade(unidade).create(
        unidade=unidade,
        categoria=categoria,
        nome="Produto de teste",
        preco=Decimal("10.00"),
    )
    ator = Usuario.objects.create_user(username="qa-pix-" + sufixo)
    VinculoUsuarioUnidade.objects.create(
        usuario=ator, unidade=unidade, papel="gerente_unidade"
    )
    dados = {
        "slug_unidade": unidade.slug,
        "tipo_entrega": "retirada",
        "cliente_nome": "Teste tecnico",
        "cliente_telefone": "31999990000",
        "itens": [{"produto_id": produto.id, "quantidade": 1}],
    }
    status, criacao = requisitar("/api/pedidos/", dados)
    assert status == 201, (status, criacao)
    pagamento = Pagamento.objetos.por_unidade(unidade).get()
    identificadores.append(pagamento.identificador_gateway)
    GatewayPixFalso().aprovar(pagamento.identificador_gateway)
    for _ in range(2):
        status, resposta = requisitar(
            "/api/webhooks/pagamentos/",
            {
                "identificador_gateway": pagamento.identificador_gateway,
                "estado": "estado_ignorado",
            },
            assinatura=True,
        )
        assert status == 200
    aguardar(
        lambda: (
            Pagamento.objetos.por_unidade(unidade)
            .filter(pk=pagamento.pk, estado="aprovado")
            .exists()
        )
    )
    status, acompanhamento = requisitar(
        "/api/pedidos/" + criacao["codigo_publico"] + "/"
    )
    assert acompanhamento["estado"] == "confirmado", acompanhamento
    estacao = uuid.uuid4()
    comanda, _ = reservar_comanda(unidade=unidade, estacao=estacao)
    comando = {
        "unidade": unidade,
        "comanda_id": comanda.id,
        "estacao": estacao,
        "reserva": comanda.reserva,
        "ator": ator,
    }
    autorizar_envio_comanda(**comando)
    pagamento.pedido.refresh_from_db()
    assert pagamento.pedido.estado == "confirmado"
    registrar_disparo_comanda(**comando)
    pagamento.pedido.refresh_from_db()
    assert pagamento.pedido.estado == "em_preparo"
    print("SEQUENCIA_ACEITE_IMPRESSAO_SIMULADA_PREPARO=OK", flush=True)
    assert pagamento.pedido.eventos.filter(tipo="pagamento_confirmado").count() == 1
    print("HTTP_CHECKOUT_WEBHOOK_DUPLICADO_WORKER_CONFIRMACAO=OK", flush=True)

    for estado in ("pronto", "concluido"):
        transicionar_pedido(
            pedido_id=pagamento.pedido_id,
            unidade=unidade,
            para_estado=estado,
            ator=ator,
        )
    tarefas.append(executar_estorno.delay(pagamento.id, ator.id).id)
    aguardar(
        lambda: (
            Pagamento.objetos.por_unidade(unidade)
            .filter(pk=pagamento.pk, estado="estornado")
            .exists()
        )
    )
    pagamento.pedido.refresh_from_db()
    assert pagamento.pedido.estado == "concluido"
    assert pagamento.pedido.eventos.filter(tipo="estorno_pos_conclusao").count() == 1
    print("ESTORNO_ASSINCRONO_POS_CONCLUSAO=OK", flush=True)

    status, expiracao = requisitar("/api/pedidos/", dados)
    assert status == 201
    vencido = Pagamento.objetos.por_unidade(unidade).get(
        pedido__codigo_publico=expiracao["codigo_publico"]
    )
    identificadores.append(vencido.identificador_gateway)
    vencido.expira_em = timezone.now() - timedelta(seconds=1)
    vencido.save(update_fields=["expira_em"])
    tarefas.append(expirar_pagamentos_pendentes.delay().id)
    aguardar(
        lambda: (
            Pedido.objetos.por_unidade(unidade)
            .filter(pk=vencido.pedido_id, estado="cancelado")
            .exists()
        )
    )
    print("EXPIRACAO_ASSINCRONA_E_CANCELAMENTO=OK", flush=True)

    status, falha = requisitar("/api/pedidos/", dados)
    assert status == 201
    indisponivel = Pagamento.objetos.por_unidade(unidade).get(
        pedido__codigo_publico=falha["codigo_publico"]
    )
    identificadores.append(indisponivel.identificador_gateway)
    CobrancaFalsa.objects.filter(
        identificador_gateway=indisponivel.identificador_gateway
    ).delete()
    tarefas.append(
        processar_evento_pagamento.delay(indisponivel.identificador_gateway).id
    )
    aguardar(
        lambda: TarefaMorta.objects.filter(
            payload__args__0=indisponivel.identificador_gateway
        ).exists()
    )
    morta = TarefaMorta.objects.get(payload__args__0=indisponivel.identificador_gateway)
    assert morta.tentativas == 6, morta.tentativas
    print("RETRY_REAL_5_REPETICOES_6_TENTATIVAS_TAREFA_MORTA=OK", flush=True)
    print(json.dumps({"slug_temporario": unidade.slug, "tarefas": tarefas}), flush=True)
finally:
    if unidade:
        assert unidade.slug == "qa-pix-" + sufixo
        for identificador in identificadores:
            TarefaMorta.objects.filter(payload__args__0=identificador).delete()
        Pagamento.objetos.por_unidade(unidade).delete()
        ComandaImpressao.objetos.por_unidade(unidade).delete()
        EstacaoImpressao.objetos.por_unidade(unidade).delete()
        Pedido.objetos.por_unidade(unidade).delete()
        CobrancaFalsa.objects.filter(identificador_gateway__in=identificadores).delete()
        Produto.objetos.por_unidade(unidade).delete()
        Categoria.objetos.por_unidade(unidade).delete()
        SequenciaPedido.objects.filter(unidade=unidade).delete()
        unidade.delete()
    if ator:
        ator.delete()
    print("DADOS_TEMPORARIOS_REMOVIDOS=OK", flush=True)
