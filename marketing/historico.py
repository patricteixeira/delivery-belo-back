import re
import unicodedata

from django.core.paginator import Paginator
from django.db.models import Count, Exists, Max, OuterRef, Q, Sum, Window
from django.db.models.functions import RowNumber
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from mensagens.models import Contato
from pedidos.models import EstadoPedido, Pedido

from .interacoes import CLIQUES, MOVIMENTOS
from .models import VisitaProduto
from .servicos import ativas
from .visitas import PRAZO
from .visoes import AdministracaoMarketingView

FILTROS_ACOES = {
    "adicionou": {"adicionar"},
    "retirou": {"retirar"},
    "clicou": set(CLIQUES),
}

SEM_VENDA = (EstadoPedido.CRIADO, EstadoPedido.CANCELADO)


class Consulta(serializers.Serializer):
    busca = serializers.CharField(max_length=100, allow_blank=True, default="")
    filtro = serializers.ChoiceField(
        choices=[
            "todos",
            "comprou",
            "sem_compra",
            "viu_sem_comprar",
            "autorizou",
            *FILTROS_ACOES,
        ],
        default="todos",
    )
    pagina = serializers.IntegerField(min_value=1, default=1)
    incluir_interacoes = serializers.BooleanField(default=False)
    pessoa = serializers.CharField(max_length=64, default="")


def texto(valor):
    return "".join(
        letra
        for letra in unicodedata.normalize("NFD", valor.casefold())
        if not unicodedata.combining(letra)
    )


def agrupar(unidade, pedidos, visitas, consulta):
    pessoas = {}

    def incluir(chave, telefone, data, nome=""):
        if chave not in pessoas:
            identificador = salted_hmac(
                "marketing.cliente", f"{unidade.pk}:{chave}", algorithm="sha256"
            ).hexdigest()[:32]
            pessoas[chave] = {
                "id": identificador,
                "telefone": telefone,
                "nome": "",
                "compras": 0,
                "visitas": 0,
                "sem_compra": 0,
                "cliques": 0,
                "adicionados": 0,
                "retirados": 0,
                "canais": [],
                "ultima_atividade": data,
            }
        pessoa = pessoas[chave]
        pessoa["ultima_atividade"] = max(pessoa["ultima_atividade"], data)
        if nome and not pessoa["nome"]:
            pessoa["nome"] = nome
        return pessoa

    por_numero = (
        pedidos.order_by()
        .annotate(
            posicao=Window(
                RowNumber(),
                partition_by="cliente_telefone",
                order_by=["-criado_em", "-id"],
            ),
            compras=Window(
                Count("id", filter=~Q(estado__in=SEM_VENDA)),
                partition_by="cliente_telefone",
            ),
        )
        .filter(posicao=1)
    )
    for telefone, data, nome, total in por_numero.values_list(
        "cliente_telefone", "criado_em", "cliente_nome", "compras"
    ):
        incluir(telefone, telefone, data, nome)["compras"] = total

    for telefone, momento in (
        Contato.objetos.por_unidade(unidade)
        .filter(ultima_mensagem_cliente_em__isnull=False)
        .values_list("numero_e164", "ultima_mensagem_cliente_em")
    ):
        incluir(telefone, telefone, momento)["ultimo_contato"] = momento

    for contato in ativas(unidade).values(
        "telefone", "destino", "canal", "nome", "confirmada_em"
    ):
        telefone = (
            contato["destino"]
            if contato["canal"] == "whatsapp"
            else contato["telefone"]
        )
        pessoa = incluir(
            telefone or contato["destino"],
            telefone,
            contato["confirmada_em"],
            contato["nome"],
        )
        pessoa["canais"].append(
            {"canal": contato["canal"], "destino": contato["destino"]}
        )

    correspondencias = incluir_visitas(visitas, pedidos, consulta, incluir)
    yield from filtrar(pessoas, consulta, correspondencias)


def incluir_visitas(visitas, pedidos, consulta, incluir):
    busca = texto(consulta["busca"])
    correspondencias = set()
    for linha in (
        visitas.order_by()
        .values("telefone", "permissao_id", "nome_produto", "tipo")
        .annotate(
            ultima=Max("criado_em"),
            contador=Count("id"),
            pendentes=Count("id", filter=Q(tipo="visita", comprou=False)),
            unidades=Sum("quantidade"),
        )
    ):
        telefone = linha["telefone"]
        chave = telefone or linha["permissao_id"]
        pessoa = incluir(chave, telefone, linha["ultima"])
        computar(pessoa, linha)
        if (
            busca
            and busca in texto(linha["nome_produto"])
            and corresponde(linha, consulta["filtro"])
        ):
            correspondencias.add(chave)

    if busca and consulta["filtro"] not in {"viu_sem_comprar", *FILTROS_ACOES}:
        for telefone, produto in (
            pedidos.order_by()
            .values_list("cliente_telefone", "itens__nome_snapshot")
            .distinct()
        ):
            if produto and busca in texto(produto):
                correspondencias.add(telefone)
    return correspondencias


def corresponde(linha, filtro):
    if filtro == "viu_sem_comprar":
        return linha["pendentes"] > 0
    return filtro not in FILTROS_ACOES or linha["tipo"] in FILTROS_ACOES[filtro]


def computar(pessoa, linha):
    if linha["tipo"] == "visita":
        pessoa["visitas"] += linha["contador"]
        pessoa["sem_compra"] += linha["pendentes"]
    elif linha["tipo"] in MOVIMENTOS:
        campo = "adicionados" if linha["tipo"] == "adicionar" else "retirados"
        pessoa[campo] += linha["unidades"]
    else:
        pessoa["cliques"] += linha["contador"]


def filtrar(pessoas, consulta, correspondencias):
    busca = texto(consulta["busca"])
    numeros = re.sub(r"[+()\s.-]", "", busca)
    for chave, pessoa in pessoas.items():
        if not pessoa["nome"]:
            pessoa["nome"] = (
                "Cliente"
                if pessoa["telefone"]
                else "Visitante " + pessoa["id"][:6].upper()
            )
        if consulta["pessoa"]:
            if pessoa["id"] == consulta["pessoa"]:
                yield chave, pessoa
                return
            continue
        if (
            busca
            and chave not in correspondencias
            and busca not in texto(pessoa["nome"])
            and not (numeros.isdigit() and numeros in pessoa["telefone"])
            and not any(busca in texto(canal["destino"]) for canal in pessoa["canais"])
        ):
            continue
        if {
            "todos": True,
            "clicou": pessoa["cliques"],
            "adicionou": pessoa["adicionados"],
            "retirou": pessoa["retirados"],
            "comprou": pessoa["compras"],
            "sem_compra": not pessoa["compras"],
            "viu_sem_comprar": pessoa["sem_compra"],
            "autorizou": pessoa["canais"],
        }[consulta["filtro"]]:
            yield chave, pessoa


def evento_painel(item):
    base = {"produto": item.nome_produto}
    if item.tipo == "visita":
        return dict(base, tipo="visita", comprou=item.comprou, tempo_ms=item.tempo_ms)
    if item.tipo in MOVIMENTOS:
        return dict(base, tipo=item.tipo, quantidade=item.quantidade)
    return dict(base, tipo="clique", acao=CLIQUES[item.tipo])


def historico(chave, pessoa, pedidos, visitas, pagina):
    telefone = pessoa["telefone"]
    pedidos = pedidos.filter(cliente_telefone=telefone) if telefone else pedidos.none()
    if telefone:
        visitas = visitas.filter(telefone=telefone)
    elif isinstance(chave, int):
        visitas = visitas.filter(telefone="", permissao_id=chave)
    else:
        # Um endereço de e-mail isolado não identifica um navegador.
        visitas = visitas.none()
    eventos = [
        (data, "pedido", pk) for data, pk in pedidos.values_list("criado_em", "id")
    ]
    eventos.extend(
        (data, "visita", pk) for data, pk in visitas.values_list("criado_em", "id")
    )
    parte = Paginator(sorted(eventos, reverse=True), 25).get_page(pagina)
    pedidos_pagina = pedidos.filter(
        id__in=[pk for _, tipo, pk in parte if tipo == "pedido"]
    ).prefetch_related("itens")
    visitas_pagina = visitas.filter(
        id__in=[pk for _, tipo, pk in parte if tipo == "visita"]
    )
    detalhes = {
        ("pedido", pedido.pk): {
            "estado": pedido.get_estado_display(),
            "total": str(pedido.total),
            "numero": pedido.numero,
            "itens": [
                f"{item.quantidade} x {item.nome_snapshot}"
                for item in pedido.itens.all()
            ],
        }
        for pedido in pedidos_pagina
    }
    detalhes.update(
        {("visita", visita.pk): evento_painel(visita) for visita in visitas_pagina}
    )
    return {
        "historico": [
            {"data": data, "tipo": tipo, **detalhes[tipo, pk]}
            for data, tipo, pk in parte
            if (tipo, pk) in detalhes
        ],
        "pagina": parte.number,
        "paginas": parte.paginator.num_pages,
    }


@method_decorator(never_cache, name="dispatch")
class ClientesView(AdministracaoMarketingView):
    throttle_scope = "historico_marketing"

    def post(self, request, **kwargs):
        unidade = request.unidade_administrativa
        entrada = Consulta(data=request.data)
        entrada.is_valid(raise_exception=True)
        dados = entrada.validated_data
        pedidos = Pedido.objetos.por_unidade(unidade)
        compras = pedidos.exclude(estado__in=SEM_VENDA).filter(
            cliente_telefone=OuterRef("telefone"),
            criado_em__gte=OuterRef("criado_em"),
            itens__produto_id=OuterRef("produto_id"),
        )
        visitas = (
            VisitaProduto.objetos.por_unidade(unidade)
            .filter(
                permissao__unidade=unidade,
                permissao__criado_em__gt=timezone.now() - PRAZO,
            )
            .annotate(comprou=Exists(compras))
        )
        pessoas = agrupar(unidade, pedidos, visitas, dados)
        if dados["pessoa"]:
            for chave, pessoa in pessoas:
                # Versões anteriores do painel exibem apenas pedidos e visitas.
                if not dados["incluir_interacoes"]:
                    visitas = visitas.filter(tipo="visita")
                return Response(
                    historico(chave, pessoa, pedidos, visitas, dados["pagina"])
                )
            raise NotFound()
        ordenados = sorted(
            (item for _, item in pessoas),
            key=lambda item: item["ultima_atividade"],
            reverse=True,
        )
        pagina = Paginator(ordenados, 20).get_page(dados["pagina"])
        return Response(
            {
                "total": len(ordenados),
                "clientes": list(pagina),
                "pagina": pagina.number,
                "paginas": pagina.paginator.num_pages,
            }
        )
