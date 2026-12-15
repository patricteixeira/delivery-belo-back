import hashlib
import secrets
from datetime import timedelta
from uuid import NAMESPACE_URL, uuid4, uuid5

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from mensagens.models import Contato
from pagamentos.models import EstadoPagamento
from pagamentos.servicos import realizar_checkout
from pedidos.models import EstadoPedido, Pedido, TipoEntrega
from unidades.models import Unidade
from unidades.servicos import RecursoPublicoNaoEncontrado, obter_unidade_publica

from .models import AcessoCliente, PerfilCliente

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
        Q(contato__isnull=True) | Q(contato__unidade=unidade),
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
    acesso = AcessoCliente.objetos.por_unidade(unidade).create(
        unidade=unidade,
        pedido=pedido,
        pedido_endereco=pedido_endereco,
        contato=contato,
        vincula_ate=vincula_ate,
        resumo_token=_resumo(token),
        finalidade=finalidade,
        expira_em=agora + DURACOES[finalidade],
    )
    return token, acesso


def _perfil_do_acesso(acesso):
    titular = (
        {"contato_id": acesso.contato_id} if acesso.contato_id else {"acesso": acesso}
    )
    return (
        PerfilCliente.objetos.por_unidade(acesso.unidade_id)
        .filter(pedido__unidade_id=acesso.unidade_id, **titular)
        .select_related("pedido")
        .first()
    )


def _enderecos_lembrados(acesso, perfil):
    if perfil is not None:
        return perfil.enderecos
    pedido = acesso.pedido_endereco
    if pedido is None or pedido.unidade_id != acesso.unidade_id or not pedido.endereco:
        return []
    # Mantém o ID estável desde a primeira consulta de um endereço já existente.
    identificador = uuid5(
        NAMESPACE_URL, f"belo:cliente:endereco:{pedido.codigo_publico}"
    )
    return [{"id": str(identificador), "endereco": pedido.endereco}]


def _serializar_pedido_recente(pedido):
    return {
        "id": pedido.id,
        "numero": pedido.numero,
        "criado_em": pedido.criado_em.isoformat(),
        "itens": [
            {
                "produto_id": item.produto_id,
                "nome": item.nome_snapshot,
                "preco": f"{item.preco_unitario_snapshot:.2f}",
                "quantidade": item.quantidade,
                "observacao": item.observacao,
                "adicionais": [
                    {
                        "id": adicional.adicional_id,
                        "nome": adicional.nome_snapshot,
                        "acrescimo_preco": f"{adicional.acrescimo_preco_snapshot:.2f}",
                    }
                    for adicional in item.adicionais.all()
                ],
            }
            for item in pedido.itens.all()
        ],
    }


def _pedidos_recentes(unidade, acesso, perfil):
    autorizados = Q(pk=acesso.pedido_id)
    if perfil is not None:
        # O pedido mais recente de um perfil anterior à migração já era lembrado.
        autorizados |= Q(pk=perfil.pedido_id) | Q(perfis_de_recompra=perfil)
    pedidos = (
        Pedido.objetos.por_unidade(unidade)
        .filter(autorizados, pagamentos__estado=EstadoPagamento.APROVADO)
        .exclude(estado=EstadoPedido.CANCELADO)
        .distinct()
        .order_by("-criado_em", "-id")
        .prefetch_related("itens__adicionais")[:5]
    )
    return [_serializar_pedido_recente(pedido) for pedido in pedidos]


def consultar_cliente(slug_unidade, token, *, incluir_pedidos=False):
    unidade = _unidade(slug_unidade)
    acesso = (
        _acesso(unidade, token)
        .select_related("pedido", "pedido_endereco", "contato")
        .first()
    )
    if acesso is None:
        return None
    perfil = _perfil_do_acesso(acesso)
    pedido = perfil.pedido if perfil is not None else acesso.pedido
    if pedido is None:
        # Primeira compra pelo bot: só o número, que o WhatsApp já verificou.
        return {
            "nome": "",
            "telefone": acesso.contato.numero_e164 if acesso.contato else "",
            "endereco": {},
            "enderecos": [],
            "tipo_entrega": "entrega",
        }
    enderecos = _enderecos_lembrados(acesso, perfil)
    pedidos_recentes = (
        _pedidos_recentes(unidade, acesso, perfil) if incluir_pedidos else []
    )
    return {
        "nome": pedido.cliente_nome,
        "telefone": pedido.cliente_telefone,
        "endereco": enderecos[0]["endereco"] if enderecos else {},
        "enderecos": enderecos,
        "tipo_entrega": pedido.tipo_entrega,
        **({"pedidos_recentes": pedidos_recentes} if pedidos_recentes else {}),
    }


def esquecer_cliente(slug_unidade, token):
    _acesso(_unidade(slug_unidade), token).delete()


def _reconhece_cliente(acesso, perfil, pedido):
    if acesso is None:
        return False
    if acesso.contato_id is not None:
        # O número informado para entrega pode mudar. A identidade veio do link do bot.
        return True
    anterior = perfil.pedido if perfil is not None else acesso.pedido
    return anterior is not None and anterior.cliente_telefone == pedido.cliente_telefone


def _atualizar_enderecos(enderecos, endereco, endereco_salvo_id):
    escolhido = next(
        (salvo for salvo in enderecos if salvo["id"] == str(endereco_salvo_id)), None
    )
    if escolhido is None:
        escolhido = next(
            (salvo for salvo in enderecos if salvo["endereco"] == endereco), None
        )
    identificador = escolhido["id"] if escolhido is not None else str(uuid4())
    return [
        {"id": identificador, "endereco": endereco},
        *(
            salvo
            for salvo in enderecos
            if salvo["id"] != identificador and salvo["endereco"] != endereco
        ),
    ]


def _salvar_perfil(acesso, perfil, pedido, endereco_salvo_id):
    # Um retry de uma compra anterior não troca o endereço do pedido mais recente.
    if perfil is not None and perfil.pedido_id >= pedido.id:
        return
    pedido_anterior = perfil.pedido_id if perfil is not None else acesso.pedido_id
    enderecos = _enderecos_lembrados(acesso, perfil)
    if pedido.tipo_entrega == TipoEntrega.ENTREGA:
        enderecos = _atualizar_enderecos(enderecos, pedido.endereco, endereco_salvo_id)
    if perfil is None:
        perfil = PerfilCliente(
            unidade_id=acesso.unidade_id,
            contato_id=acesso.contato_id,
            acesso=None if acesso.contato_id else acesso,
        )
    perfil.pedido = pedido
    perfil.enderecos = enderecos
    perfil.save()
    perfil.pedidos_lembrados.add(pedido)
    if pedido_anterior and pedido_anterior != pedido.id:
        perfil.pedidos_lembrados.add(pedido_anterior)


def _vincular_ao_contato(pedido, acesso):
    # Vale mesmo se o telefone do formulário mudar: ele é o que o entregador liga;
    # quem provou o número foi o WhatsApp.
    if (
        pedido.contato_whatsapp_id is not None
        or acesso is None
        or acesso.contato_id is None
        or acesso.vincula_ate is None
        or acesso.vincula_ate <= timezone.now()
    ):
        return
    pedido.contato_whatsapp_id = acesso.contato_id
    pedido.save(update_fields=["contato_whatsapp", "atualizado_em"])


@transaction.atomic
def finalizar_compra_com_cliente(
    dados, lembrar_cliente, token_anterior, *, endereco_salvo_id=None
):
    # O checkout já serializa pedidos da mesma unidade, inclusive reenvios.
    pedido = realizar_checkout(**dados, lembrar_cliente=lembrar_cliente is True)
    if pedido.unidade.slug != "bh":
        return pedido, None
    unidade = _unidade(pedido.unidade.slug)
    anterior = (
        _acesso(unidade, token_anterior)
        .select_related("pedido", "pedido_endereco")
        .select_for_update(of=("self",))
        .first()
        if token_anterior
        else None
    )
    _vincular_ao_contato(pedido, anterior)
    if lembrar_cliente is None:
        return pedido, None
    perfil = _perfil_do_acesso(anterior) if anterior else None
    if lembrar_cliente and _reconhece_cliente(anterior, perfil, pedido):
        _salvar_perfil(anterior, perfil, pedido, endereco_salvo_id)
        anterior.expira_em = timezone.now() + DURACAO_NAVEGADOR
        anterior.save(update_fields=["expira_em"])
        return pedido, token_anterior
    codigo = ""
    if lembrar_cliente:
        codigo, acesso = _novo_acesso(unidade, pedido, None, "navegador")
        _salvar_perfil(acesso, None, pedido, endereco_salvo_id)
    if anterior:
        anterior.delete()
    return pedido, codigo


def _pedidos_para_link(unidade, pedido_id):
    return (
        Pedido.objetos.por_unidade(unidade)
        .filter(pk=pedido_id, pagamentos__estado=EstadoPagamento.APROVADO)
        .exclude(estado=EstadoPedido.CANCELADO)
    )


@transaction.atomic
def emitir_link_cliente(unidade, pedido_id):
    _unidade(unidade.slug)
    pedido = (
        _pedidos_para_link(unidade, pedido_id).select_for_update(of=("self",)).first()
    )
    if pedido is None:
        raise RecursoPublicoNaoEncontrado
    AcessoCliente.objetos.por_unidade(unidade).filter(
        pedido=pedido, finalidade="link", usado_em__isnull=True
    ).delete()
    endereco = pedido if pedido.tipo_entrega == TipoEntrega.ENTREGA else None
    codigo, _ = _novo_acesso(unidade, pedido, endereco, "link")
    return {"caminho": f"/bh/identificar#cliente={codigo}", "validade_minutos": 15}


@transaction.atomic
def emitir_link_bot(*, contato: Contato) -> str:
    """Link do cardápio para o número que chamou o bot."""
    unidade = _unidade(contato.unidade.slug)
    pagos = (
        Pedido.objetos.por_unidade(unidade)
        .filter(
            Q(contato_whatsapp=contato)
            | Q(contato_whatsapp__isnull=True, cliente_telefone=contato.numero_e164),
            lembrar_cliente__isnull=True,
            pagamentos__estado="aprovado",
        )
        .order_by("-criado_em", "-id")
    )
    codigo, _ = _novo_acesso(
        unidade,
        pagos.first(),
        pagos.filter(tipo_entrega="entrega").first(),
        "bot",
        contato=contato,
    )
    return f"/bh#cliente={codigo}"


@transaction.atomic
def entrar_por_link(slug_unidade, codigo, *, token_anterior=""):
    unidade = _unidade(slug_unidade)
    if token_anterior:
        # A adoção de um perfil usa a mesma trava do checkout desta unidade.
        Unidade.objects.select_for_update().get(pk=unidade.pk)
    # Trava só o acesso: o pedido é opcional e o Postgres recusa FOR UPDATE no lado
    # anulável do join.
    acesso = (
        _acesso(unidade, codigo, ("link", "bot"))
        .select_related("contato")
        .select_for_update(of=("self",))
        .first()
    )
    if acesso is None:
        raise RecursoPublicoNaoEncontrado
    endereco = acesso.pedido_endereco
    if acesso.finalidade == "link":
        # Também limita os links emitidos antes da mudança de escopo.
        pedido = _pedidos_para_link(unidade, acesso.pedido_id).first()
        if pedido is None:
            raise RecursoPublicoNaoEncontrado
        endereco = pedido if pedido.tipo_entrega == TipoEntrega.ENTREGA else None
    agora = timezone.now()
    acesso.usado_em = agora
    acesso.save(update_fields=["usado_em"])
    if token_anterior and acesso.finalidade == "bot" and acesso.contato_id:
        _adotar_perfil_do_navegador(unidade, acesso, token_anterior)
    vinculo = (
        {"contato": acesso.contato, "vincula_ate": agora + DURACAO_VINCULO_CONTATO}
        if acesso.finalidade == "bot"
        else {}
    )
    token, _ = _novo_acesso(unidade, acesso.pedido, endereco, "navegador", **vinculo)
    return token


def _adotar_perfil_do_navegador(unidade, acesso_bot, token_anterior):
    acesso_anterior = (
        _acesso(unidade, token_anterior)
        .filter(contato__isnull=True)
        .select_for_update(of=("self",))
        .first()
    )
    if acesso_anterior is None:
        return
    perfil = _perfil_do_acesso(acesso_anterior)
    if (
        perfil is None
        or perfil.pedido.cliente_telefone != acesso_bot.contato.numero_e164
        or _perfil_do_acesso(acesso_bot) is not None
    ):
        return
    perfil.acesso = None
    perfil.contato_id = acesso_bot.contato_id
    perfil.save(update_fields=["acesso", "contato", "atualizado_em"])
    acesso_anterior.delete()
