"""Avisos operacionais derivados do estado real, sem refazer pagamentos ou corridas."""

from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone

from pagamentos.models import Pagamento

from .models import ComandaImpressao, EntregaIfood, Pedido


def alertas_da_fila(unidade):
    agora = timezone.now()
    limite = agora - timedelta(minutes=1)
    avisos = []

    def avisar(codigo, mensagem):
        avisos.append({"codigo": codigo, "mensagem": mensagem})

    pendentes = ComandaImpressao.objetos.por_unidade(unidade).filter(
        pedido__estado__in=["confirmado", "em_preparo", "pronto"],
        disparada_em__isnull=True,
        pedido__aceito_em__isnull=False,
        criado_em__lte=limite,
    )
    for numero in pendentes.values_list("pedido__numero", flat=True):
        avisar(
            "impressao",
            f"{numero} · Pedido pago sem confirmação de impressão há 1 min. "
            "Confira a comanda e a estação da cozinha antes de reenviar.",
        )
    atrasados = Pedido.objetos.por_unidade(unidade).filter(
        Q(estado="confirmado", aceito_em__isnull=True, atualizado_em__lte=limite)
        | Q(estado="em_preparo", atualizado_em__lte=agora - timedelta(minutes=90))
    )
    for numero, estado in atrasados.values_list("numero", "estado"):
        texto = (
            "Aguardando aceite há mais de um minuto."
            if estado == "confirmado"
            else "Em preparo há mais de 90 minutos. Confira se já foi entregue."
        )
        avisar("pedido", f"{numero} · {texto}")
    pagamentos = Pagamento.objetos.por_unidade(unidade).filter(
        estado="pendente", pedido__estado="criado"
    )
    if pagamentos.filter(expira_em__lt=limite).exists() or (
        cache.get("belo:pix:atrasado") and pagamentos.exists()
    ):
        avisar(
            "pagamento",
            "Há pagamentos aguardando conferência do sistema. "
            "Confira os pedidos criados antes de preparar ou cobrar novamente.",
        )
    entregas = (
        EntregaIfood.objects.filter(pedido__unidade=unidade)
        .exclude(pedido__estado__in=["cancelado", "concluido"])
        .filter(
            Q(estado__in=["falhou", "incerto", "cancelada"])
            | Q(
                estado__in=["pendente", "enviando"],
                criado_em__lte=agora - timedelta(seconds=90),
            )
        )
    )
    for numero in entregas.values_list("pedido__numero", flat=True):
        avisar(
            "entrega",
            f"{numero} · Corrida sem confirmação. "
            "Confira no iFood antes de solicitar outro entregador.",
        )
    if (
        unidade.slug == settings.IFOOD_ENTREGA_AUTOMATICA_UNIDADE
        and cache.get(f"ifood:falhas-polling:{settings.IFOOD_LOJA_ID}", 0) >= 3
    ):
        avisar(
            "ifood",
            "O iFood parou de atualizar as entregas. "
            "Acompanhe as corridas no aplicativo até o aviso desaparecer.",
        )
    return avisos
