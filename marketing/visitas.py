import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import DatabaseError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from cardapio.servicos import obter_produto_publico
from clientes.cookies import NOME_COOKIE
from clientes.servicos import consultar_cliente
from unidades.models import Unidade
from unidades.servicos import RecursoPublicoNaoEncontrado

from .interacoes import VERSAO, registrar_lote
from .models import PermissaoVisitas, VisitaProduto

PRAZO = timedelta(days=90)
RECUSA = "recusada"


def nome_cookie(unidade):
    return f"belo_visitas_{unidade.slug}"


def resumo(codigo):
    return hashlib.sha256(codigo.encode()).hexdigest()


def permissao_atual(request, unidade, *, bloquear=False):
    codigo = request.COOKIES.get(nome_cookie(unidade))
    if not codigo or codigo == RECUSA:
        return None
    lista = PermissaoVisitas.objetos.por_unidade(unidade)
    if bloquear:
        lista = lista.select_for_update()
    return lista.filter(
        resumo=resumo(codigo), criado_em__gt=timezone.now() - PRAZO
    ).first()


def vincular_visitas(request, pedido):
    # Apenas as visitas ainda sem identificação na sessão recente desta compra.
    if (
        not request.COOKIES.get(nome_cookie(pedido.unidade))
        or not settings.MARKETING_SOMENTE_META
    ):
        return
    try:
        with transaction.atomic():
            permissao = permissao_atual(request, pedido.unidade, bloquear=True)
            if permissao:
                VisitaProduto.objetos.por_unidade(pedido.unidade).filter(
                    permissao=permissao,
                    telefone="",
                    criado_em__range=(
                        pedido.criado_em - timedelta(hours=2),
                        pedido.criado_em,
                    ),
                ).update(telefone=pedido.cliente_telefone)
    except DatabaseError:
        # Um erro de estatística nunca deve interromper um pedido aceito.
        logging.getLogger(__name__).warning(
            "Não foi possível vincular as visitas à compra."
        )


def registrar_escolha(unidade, permissao, aceitar, versao="visitas-v1"):
    if aceitar and not settings.MARKETING_SOMENTE_META:
        raise PermissionDenied()
    if aceitar and permissao:
        if versao == VERSAO and permissao.versao != VERSAO:
            permissao.versao = versao
            permissao.save(update_fields=["versao"])
        return Response({"escolha": True, "detalhada": permissao.versao == VERSAO})
    if permissao:
        permissao.delete()
    codigo = RECUSA
    if aceitar:
        codigo = secrets.token_urlsafe(32)
        PermissaoVisitas.objetos.por_unidade(unidade).create(
            unidade=unidade, resumo=resumo(codigo), versao=versao
        )
    resposta = Response({"escolha": aceitar, "detalhada": aceitar and versao == VERSAO})
    resposta.set_cookie(
        nome_cookie(unidade),
        codigo,
        httponly=True,
        secure=settings.SESSION_COOKIE_SECURE,
        samesite="Lax",
        path="/api/",
        max_age=int(PRAZO.total_seconds()),
    )
    return resposta


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class VisitasView(APIView):
    authentication_classes = ()
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "visitas"

    def get(self, request, slug_unidade):
        unidade = get_object_or_404(Unidade, slug=slug_unidade, ativo=True)
        if not settings.MARKETING_SOMENTE_META:
            return Response({"escolha": False})
        escolha = None
        if request.COOKIES.get(nome_cookie(unidade)) == RECUSA:
            escolha = False
        elif permissao := permissao_atual(request, unidade):
            return Response({"escolha": True, "detalhada": permissao.versao == VERSAO})
        return Response({"escolha": escolha})

    @transaction.atomic
    def post(self, request, slug_unidade):
        unidade = get_object_or_404(Unidade, slug=slug_unidade, ativo=True)
        if not isinstance(request.data, dict):
            raise serializers.ValidationError("Escolha uma opção.")
        permissao = permissao_atual(request, unidade, bloquear=True)
        if set(request.data) == {"permitir"} and isinstance(
            request.data["permitir"], bool
        ):
            return registrar_escolha(unidade, permissao, request.data["permitir"])
        if request.data.get("permitir") is True and request.data == {
            "permitir": True,
            "versao": VERSAO,
        }:
            return registrar_escolha(unidade, permissao, True, VERSAO)
        if set(request.data) == {"eventos"}:
            if (
                not permissao
                or permissao.versao != VERSAO
                or not settings.MARKETING_SOMENTE_META
            ):
                raise PermissionDenied()
            registrar_lote(
                unidade,
                permissao,
                telefone_cliente(request, slug_unidade),
                request.data["eventos"],
            )
            return Response({"ok": True})
        return registrar_abertura(request, unidade, permissao)


def telefone_cliente(request, slug_unidade):
    acesso = request.COOKIES.get(NOME_COOKIE)
    cliente = consultar_cliente(slug_unidade, acesso) if acesso else None
    return cliente["telefone"] if cliente else ""


def registrar_abertura(request, unidade, permissao):
    slug_unidade = unidade.slug
    if set(request.data) != {"produto_id"}:
        raise serializers.ValidationError("Informe apenas o produto.")
    if not permissao or not settings.MARKETING_SOMENTE_META:
        raise PermissionDenied()
    produto_id = serializers.IntegerField(
        min_value=1, max_value=2**63 - 1
    ).run_validation(request.data["produto_id"])
    try:
        produto = obter_produto_publico(slug_unidade, produto_id)
    except RecursoPublicoNaoEncontrado as erro:
        raise NotFound() from erro
    telefone = telefone_cliente(request, slug_unidade)
    lista = VisitaProduto.objetos.por_unidade(unidade)
    campos = {
        "permissao": permissao,
        "telefone": telefone,
        "produto_id": produto.pk,
        "tipo": "visita",
    }
    if not lista.filter(
        **campos, criado_em__gt=timezone.now() - timedelta(seconds=10)
    ).exists():
        lista.create(unidade=unidade, nome_produto=produto.nome, **campos)
    return Response({"ok": True})
