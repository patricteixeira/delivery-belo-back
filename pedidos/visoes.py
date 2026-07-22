from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from config.excecoes import TransicaoPedidoInvalidaApi
from contas.autenticacao import AutenticacaoSessao

from .permissoes import AcessoUnidadeAdministrativa
from .serializadores import (
    AlteracaoEstadoPedidoSerializer,
    FiltroFilaPedidosSerializer,
    PedidoAdministrativoSerializer,
    UnidadeAdministrativaSerializer,
)
from .servicos import (
    CancelamentoAguardaPagamento,
    MotivoCancelamentoObrigatorio,
    PedidoOperacionalNaoEncontrado,
    PermissaoOperacionalNegada,
    TransicaoPedidoInvalida,
    alterar_estado_pedido,
    consultar_fila_pedidos,
)


class BaseAdministrativaPedidoView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)


@method_decorator(never_cache, name="dispatch")
class FilaPedidosAdministrativaView(BaseAdministrativaPedidoView):
    def get(self, request, **_kwargs) -> Response:
        filtro = FiltroFilaPedidosSerializer(data=request.query_params)
        filtro.is_valid(raise_exception=True)
        pedidos = consultar_fila_pedidos(
            unidade=request.unidade_administrativa,
            estado=filtro.validated_data.get("estado"),
        )
        return Response(
            {
                "unidade": UnidadeAdministrativaSerializer(
                    request.unidade_administrativa
                ).data,
                "pedidos": PedidoAdministrativoSerializer(pedidos, many=True).data,
            }
        )


@method_decorator(never_cache, name="dispatch")
class EstadoPedidoAdministrativoView(BaseAdministrativaPedidoView):
    def patch(
        self,
        request,
        pedido_id: int,
        **_kwargs,
    ) -> Response:
        entrada = AlteracaoEstadoPedidoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            pedido = alterar_estado_pedido(
                pedido_id=pedido_id,
                unidade=request.unidade_administrativa,
                para_estado=entrada.validated_data["estado"],
                motivo=entrada.validated_data["motivo"],
                ator=request.user,
            )
        except PedidoOperacionalNaoEncontrado as erro:
            raise NotFound from erro
        except PermissaoOperacionalNegada as erro:
            raise PermissionDenied from erro
        except MotivoCancelamentoObrigatorio as erro:
            raise ValidationError({"motivo": [str(erro)]}) from erro
        except (CancelamentoAguardaPagamento, TransicaoPedidoInvalida) as erro:
            raise TransicaoPedidoInvalidaApi from erro

        return Response(PedidoAdministrativoSerializer(pedido).data)
