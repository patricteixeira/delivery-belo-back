import hashlib
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from pagamentos.servicos import realizar_checkout
from pedidos.models import Pedido
from unidades.servicos import RecursoPublicoNaoEncontrado, obter_unidade_publica

from .models import AcessoCliente

DURACAO_NAVEGADOR = timedelta(days=180)
DURACAO_LINK = timedelta(minutes=15)


def _unidade(slug):
    if slug != "bh":
        raise RecursoPublicoNaoEncontrado
    return obter_unidade_publica(slug)


def _resumo(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _acesso(unidade, token, finalidade="navegador"):
    return AcessoCliente.objetos.por_unidade(unidade).filter(
        resumo_token=_resumo(token),
        finalidade=finalidade,
        expira_em__gt=timezone.now(),
        usado_em__isnull=True,
        pedido__unidade=unidade,
    )


def _novo_acesso(pedido, pedido_endereco, finalidade):
    token = secrets.token_urlsafe(32)
    agora = timezone.now()
    AcessoCliente.objetos.por_unidade(pedido.unidade).filter(
        expira_em__lte=agora
    ).delete()
    AcessoCliente.objetos.por_unidade(pedido.unidade).create(
        unidade=pedido.unidade,
        pedido=pedido,
        pedido_endereco=pedido_endereco,
        resumo_token=_resumo(token),
        finalidade=finalidade,
        expira_em=agora + (DURACAO_LINK if finalidade == "link" else DURACAO_NAVEGADOR),
    )
    return token


def consultar_cliente(slug_unidade, token):
    unidade = _unidade(slug_unidade)
    acesso = _acesso(unidade, token).select_related("pedido", "pedido_endereco").first()
    if acesso is None:
        return None
    endereco = acesso.pedido_endereco
    return {
        "nome": acesso.pedido.cliente_nome,
        "telefone": acesso.pedido.cliente_telefone,
        "endereco": endereco.endereco
        if endereco and endereco.unidade_id == unidade.id
        else {},
        "tipo_entrega": acesso.pedido.tipo_entrega,
    }


def esquecer_cliente(slug_unidade, token):
    _acesso(_unidade(slug_unidade), token).delete()


@transaction.atomic
def finalizar_compra_com_cliente(dados, lembrar_cliente, token_anterior):
    pedido = realizar_checkout(**dados)
    if lembrar_cliente is None:
        return pedido, None
    unidade = _unidade(pedido.unidade.slug)
    anterior = (
        _acesso(unidade, token_anterior)
        .select_related("pedido", "pedido_endereco")
        .first()
    )
    endereco = pedido if pedido.tipo_entrega == "entrega" else None
    mesmo_cliente = (
        anterior and anterior.pedido.cliente_telefone == pedido.cliente_telefone
    )
    if mesmo_cliente and endereco is None:
        endereco = anterior.pedido_endereco
    if lembrar_cliente and mesmo_cliente:
        anterior.pedido = pedido
        anterior.pedido_endereco = endereco
        anterior.expira_em = timezone.now() + DURACAO_NAVEGADOR
        anterior.save(update_fields=["pedido", "pedido_endereco", "expira_em"])
        return pedido, token_anterior
    codigo = _novo_acesso(pedido, endereco, "navegador") if lembrar_cliente else ""
    if anterior:
        anterior.delete()
    return pedido, codigo


@transaction.atomic
def emitir_link_cliente(unidade, pedido_id):
    _unidade(unidade.slug)
    pedido = (
        Pedido.objetos.por_unidade(unidade)
        .filter(
            id=pedido_id,
            pagamentos__estado="aprovado",
        )
        .first()
    )
    if pedido is None:
        raise RecursoPublicoNaoEncontrado
    # Apenas a equipe autorizada pode gerar este acesso. O telefone digitado pelo
    # consumidor nunca permite consultar histórico ou obter um link pessoal.
    endereco = (
        Pedido.objetos.por_unidade(unidade)
        .filter(
            cliente_telefone=pedido.cliente_telefone,
            tipo_entrega="entrega",
            pagamentos__estado="aprovado",
        )
        .order_by("-criado_em", "-id")
        .first()
    )
    codigo = _novo_acesso(pedido, endereco, "link")
    return {"caminho": f"/bh/identificar#cliente={codigo}", "validade_minutos": 15}


@transaction.atomic
def entrar_por_link(slug_unidade, codigo):
    unidade = _unidade(slug_unidade)
    acesso = _acesso(unidade, codigo, "link").select_for_update().first()
    if acesso is None:
        raise RecursoPublicoNaoEncontrado
    acesso.usado_em = timezone.now()
    acesso.save(update_fields=["usado_em"])
    return _novo_acesso(acesso.pedido, acesso.pedido_endereco, "navegador")
