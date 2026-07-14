from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from config.excecoes import CredenciaisInvalidasApi

from .autenticacao import AutenticacaoSessao
from .serializadores import ContextoSessaoSerializer, CredenciaisEntradaSerializer
from .servicos import (
    CredenciaisInvalidas,
    autenticar_usuario,
    construir_contexto_sessao,
    encerrar_sessao,
)


@method_decorator(never_cache, name="dispatch")
@method_decorator(ensure_csrf_cookie, name="dispatch")
class PrepararCsrfView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = ()

    def get(self, request) -> Response:
        get_token(request)
        return Response({"estado": "csrf_configurado"})


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class EntrarView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "autenticacao"

    def post(self, request) -> Response:
        entrada = CredenciaisEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            usuario = autenticar_usuario(
                requisicao=request,
                identificador=entrada.validated_data["identificador"],
                senha=entrada.validated_data["senha"],
            )
        except CredenciaisInvalidas as erro:
            raise CredenciaisInvalidasApi from erro

        contexto = construir_contexto_sessao(usuario)
        return Response(ContextoSessaoSerializer(contexto).data)


@method_decorator(never_cache, name="dispatch")
class ConsultarSessaoView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated,)

    def get(self, request) -> Response:
        contexto = construir_contexto_sessao(request.user)
        return Response(ContextoSessaoSerializer(contexto).data)


@method_decorator(never_cache, name="dispatch")
class SairView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated,)

    def post(self, request) -> Response:
        encerrar_sessao(request)
        return Response(status=status.HTTP_204_NO_CONTENT)
