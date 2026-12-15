from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

from pedidos.visoes import BaseAdministrativaPedidoView
from pedidos.visoes_publicas import BasePedidoPublicoView
from unidades.servicos import PAPEIS_GESTAO_UNIDADE, RecursoPublicoNaoEncontrado

from .cookies import NOME_COOKIE, aplicar_cookie_cliente
from .servicos import (
    consultar_cliente,
    emitir_link_cliente,
    entrar_por_link,
    esquecer_cliente,
)


@method_decorator(csrf_protect, name="dispatch")
class ClienteLembradoView(BasePedidoPublicoView):
    def get(self, request, slug_unidade):
        return Response(
            {
                "cliente": consultar_cliente(
                    slug_unidade,
                    request.COOKIES.get(NOME_COOKIE, ""),
                    incluir_pedidos=request.query_params.get("incluir_pedidos") == "1",
                )
            }
        )

    def delete(self, request, slug_unidade):
        esquecer_cliente(slug_unidade, request.COOKIES.get(NOME_COOKIE, ""))
        resposta = Response(status=204)
        aplicar_cookie_cliente(resposta, "")
        return resposta


class CodigoClienteSerializer(serializers.Serializer):
    codigo = serializers.CharField(max_length=100, allow_blank=False)


class LimiteDeCliente(AnonRateThrottle):
    scope = "cliente"


@method_decorator(csrf_protect, name="dispatch")
class EntradaClienteView(BasePedidoPublicoView):
    throttle_classes = (LimiteDeCliente,)

    def post(self, request, slug_unidade):
        entrada = CodigoClienteSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        codigo = entrar_por_link(
            slug_unidade,
            entrada.validated_data["codigo"],
            token_anterior=request.COOKIES.get(NOME_COOKIE, ""),
        )
        resposta = Response(status=204)
        aplicar_cookie_cliente(resposta, codigo)
        return resposta


class LimiteEmissaoLink(UserRateThrottle):
    scope = "emissao_link"


class LinkClienteAdministrativoView(BaseAdministrativaPedidoView):
    papeis_unidade_permitidos = PAPEIS_GESTAO_UNIDADE
    throttle_classes = (LimiteEmissaoLink,)

    def post(self, request, pedido_id, **_kwargs):
        try:
            dados = emitir_link_cliente(request.unidade_administrativa, pedido_id)
        except RecursoPublicoNaoEncontrado as erro:
            raise NotFound from erro
        resposta = Response(dados, status=201)
        resposta["Cache-Control"] = "private, no-store"
        return resposta
