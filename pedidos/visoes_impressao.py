from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from config.excecoes import ConflitoImpressao

from .serializadores import PedidoAdministrativoSerializer
from .servicos import PermissaoOperacionalNegada
from .servicos_impressao import (
    ImpressaoIndisponivel,
    autorizar_envio_comanda,
    reenviar_comanda,
    registrar_disparo_comanda,
    reservar_comanda,
)
from .visoes import BaseAdministrativaPedidoView


class ReservaImpressaoSerializer(serializers.Serializer):
    estacao = serializers.UUIDField()


class EnvioImpressaoSerializer(ReservaImpressaoSerializer):
    reserva = serializers.UUIDField()


@method_decorator(never_cache, name="dispatch")
class ReservaImpressaoView(BaseAdministrativaPedidoView):
    def post(self, request, **_kwargs):
        entrada = ReservaImpressaoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            resultado = reservar_comanda(
                unidade=request.unidade_administrativa, **entrada.validated_data
            )
        except ImpressaoIndisponivel as erro:
            raise ConflitoImpressao(str(erro)) from erro
        if resultado is None:
            return Response(status=204)
        comanda, pedido = resultado
        return Response(
            {
                "id": comanda.id,
                "reserva": str(comanda.reserva),
                "pedido": PedidoAdministrativoSerializer(pedido).data,
            }
        )


@method_decorator(never_cache, name="dispatch")
class EnvioImpressaoView(BaseAdministrativaPedidoView):
    def post(self, request, comanda_id, **_kwargs):
        entrada = EnvioImpressaoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            autorizar_envio_comanda(
                unidade=request.unidade_administrativa,
                comanda_id=comanda_id,
                ator=request.user,
                **entrada.validated_data,
            )
        except ImpressaoIndisponivel as erro:
            raise ConflitoImpressao(str(erro)) from erro
        return Response({"solicitada": True})


@method_decorator(never_cache, name="dispatch")
class RegistroDisparoImpressaoView(BaseAdministrativaPedidoView):
    def post(self, request, comanda_id, **_kwargs):
        entrada = EnvioImpressaoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            registrar_disparo_comanda(
                unidade=request.unidade_administrativa,
                comanda_id=comanda_id,
                ator=request.user,
                **entrada.validated_data,
            )
        except ImpressaoIndisponivel as erro:
            raise ConflitoImpressao(str(erro)) from erro
        return Response({"registrada": True})


@method_decorator(never_cache, name="dispatch")
class ReenvioComandaView(BaseAdministrativaPedidoView):
    def post(self, request, pedido_id, **_kwargs):
        try:
            pedido = reenviar_comanda(
                unidade=request.unidade_administrativa,
                pedido_id=pedido_id,
                ator=request.user,
            )
        except PermissaoOperacionalNegada as erro:
            raise PermissionDenied from erro
        except ImpressaoIndisponivel as erro:
            raise ConflitoImpressao(str(erro)) from erro
        return Response(PedidoAdministrativoSerializer(pedido).data)
