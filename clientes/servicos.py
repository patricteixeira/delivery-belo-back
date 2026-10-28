import hashlib
import secrets
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from mensagens.models import Contato
from pagamentos.servicos import realizar_checkout
from pedidos.models import Pedido
from unidades.servicos import RecursoPublicoNaoEncontrado, obter_unidade_publica

from .models import AcessoCliente

DURACAO_NAVEGADOR = timedelta(days=180)
DURACAO_LINK = timedelta(minutes=15)
# O cliente abre o cardápio bem depois da saudação; o link do bot dura um dia.
DURACAO_LINK_BOT = timedelta(hours=24)
# Por quanto tempo os pedidos de uma sessão aberta pelo bot avisam aquele número.
DURACAO_VINCULO_CONTATO = timedelta(hours=24)
DURACOES = {
    "link": DURACAO_LINK,
    "bot": DURACAO_LINK_BOT,
    "navegador": DURACAO_NAVEGADOR,
}


def _unidade(slug):
    if slug != "bh":
        raise RecursoPublicoNaoEncontrado
    return obter_unidade_publica(slug)


def _resumo(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _acesso(unidade, token, finalidades=("navegador",)):
    return AcessoCliente.objetos.por_unidade(unidade).filter(
        Q(pedido__isnull=True) | Q(pedido__unidade=unidade),
        resumo_token=_resumo(token),
        finalidade__in=finalidades,
        expira_em__gt=timezone.now(),
        usado_em__isnull=True,
    )


def _novo_acesso(
    unidade, pedido, pedido_endereco, finalidade, *, contato=None, vincula_ate=None
):
    token = secrets.token_urlsafe(32)
    agora = timezone.now()
    AcessoCliente.objetos.por_unidade(unidade).filter(expira_em__lte=agora).delete()
    AcessoCliente.objetos.por_unidade(unidade).create(
        unidade=unidade,
        pedido=pedido,
        pedido_endereco=pedido_endereco,
        contato=contato,
        vincula_ate=vincula_ate,
        resumo_token=_resumo(token),
        finalidade=finalidade,
        expira_em=agora + DURACOES[finalidade],
    )
    return token


def consultar_cliente(slug_unidade, token):
    unidade = _unidade(slug_unidade)
    acesso = (
        _acesso(unidade, token)
        .select_related("pedido", "pedido_endereco", "contato")
        .first()
    )
    if acesso is None:
        return None
    if acesso.pedido is None:
        # Primeira compra pelo bot: só o número, que o WhatsApp já verificou.
        return {
            "nome": "",
            "telefone": acesso.contato.numero_e164 if acesso.contato else "",
            "endereco": {},
            "tipo_entrega": "entrega",
        }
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


def _telefone_do_acesso(acesso):
    if acesso.pedido is not None:
        return acesso.pedido.cliente_telefone
    return acesso.contato.numero_e164 if acesso.contato else None


def _vincular_ao_contato(pedido, acesso):
    # Vale mesmo se o telefone do formulário mudar: ele é o que o entregador liga;
    # quem provou o número foi o WhatsApp.
    if (
        acesso is None
        or acesso.contato_id is None
        or acesso.vincula_ate is None
        or acesso.vincula_ate <= timezone.now()
    ):
        return
    pedido.contato_whatsapp_id = acesso.contato_id
    pedido.save(update_fields=["contato_whatsapp", "atualizado_em"])


@transaction.atomic
def finalizar_compra_com_cliente(dados, lembrar_cliente, token_anterior):
    pedido = realizar_checkout(**dados)
    if pedido.unidade.slug != "bh":
        return pedido, None
    unidade = _unidade(pedido.unidade.slug)
    anterior = (
        _acesso(unidade, token_anterior)
        .select_related("pedido", "pedido_endereco", "contato")
        .first()
        if token_anterior
        else None
    )
    _vincular_ao_contato(pedido, anterior)
    if lembrar_cliente is None:
        return pedido, None
    endereco = pedido if pedido.tipo_entrega == "entrega" else None
    mesmo_cliente = (
        anterior and _telefone_do_acesso(anterior) == pedido.cliente_telefone
    )
    if mesmo_cliente and endereco is None:
        endereco = anterior.pedido_endereco
    if lembrar_cliente and mesmo_cliente:
        anterior.pedido = pedido
        anterior.pedido_endereco = endereco
        anterior.expira_em = timezone.now() + DURACAO_NAVEGADOR
        anterior.save(update_fields=["pedido", "pedido_endereco", "expira_em"])
        return pedido, token_anterior
    codigo = (
        _novo_acesso(unidade, pedido, endereco, "navegador") if lembrar_cliente else ""
    )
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
    codigo = _novo_acesso(unidade, pedido, endereco, "link")
    return {"caminho": f"/bh/identificar#cliente={codigo}", "validade_minutos": 15}


@transaction.atomic
def emitir_link_bot(*, contato: Contato) -> str:
    """Link pessoal que o bot manda na saudação, ligado ao número verificado."""
    unidade = _unidade(contato.unidade.slug)
    pagos = (
        Pedido.objetos.por_unidade(unidade)
        .filter(
            cliente_telefone=contato.numero_e164,
            pagamentos__estado="aprovado",
        )
        .order_by("-criado_em", "-id")
    )
    codigo = _novo_acesso(
        unidade,
        pagos.first(),
        pagos.filter(tipo_entrega="entrega").first(),
        "bot",
        contato=contato,
    )
    return f"/bh/identificar#cliente={codigo}"


@transaction.atomic
def entrar_por_link(slug_unidade, codigo):
    unidade = _unidade(slug_unidade)
    # Trava só o acesso: o pedido é opcional e o Postgres recusa FOR UPDATE no lado
    # anulável do join.
    acesso = (
        _acesso(unidade, codigo, ("link", "bot"))
        .select_for_update(of=("self",))
        .first()
    )
    if acesso is None:
        raise RecursoPublicoNaoEncontrado
    agora = timezone.now()
    acesso.usado_em = agora
    acesso.save(update_fields=["usado_em"])
    vinculo = (
        {"contato": acesso.contato, "vincula_ate": agora + DURACAO_VINCULO_CONTATO}
        if acesso.finalidade == "bot"
        else {}
    )
    return _novo_acesso(
        unidade, acesso.pedido, acesso.pedido_endereco, "navegador", **vinculo
    )
