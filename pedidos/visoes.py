from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from config.excecoes import TransicaoPedidoInvalidaApi
from contas.autenticacao import AutenticacaoSessao

from .alertas import alertas_da_fila
from .permissoes import AcessoUnidadeAdministrativa
from .serializadores import (
    AjusteItemPedidoSerializer,
    AlteracaoEstadoPedidoSerializer,
    DesfazerTransicaoSerializer,
    FiltroFilaPedidosSerializer,
    FiltroHistoricoPedidosSerializer,
    PedidoAdministrativoSerializer,
    PedidoHistoricoSerializer,
    ResumoPedidoHistoricoSerializer,
    UnidadeAdministrativaSerializer,
)
from .servicos import (
    CancelamentoAguardaPagamento,
    ItemPedidoInvalido,
    MotivoCancelamentoObrigatorio,
    PaginaHistoricoInvalida,
    PedidoOperacionalNaoEncontrado,
    PeriodoHistoricoInvalido,
    PermissaoOperacionalNegada,
    SelecaoAdicionaisInvalida,
    TransicaoPedidoInvalida,
    aceitar_pedido,
    alterar_estado_pedido,
    consultar_fila_pedidos,
    consultar_historico_pedidos,
    consultar_pedido_historico,
    desfazer_transicao,
)
from .servicos_ajustes import ajustar_item_pago


class BaseAdministrativaPedidoView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)

    def dados_pedido(self, pedido, *, many=False):
        return PedidoAdministrativoSerializer(
            pedido, many=many, context={"request": self.request}
        ).data


@method_decorator(never_cache, name="dispatch")
class AjusteItemPedidoView(BaseAdministrativaPedidoView):
    def post(self, request, pedido_id, item_id, **_kwargs):
        entrada = AjusteItemPedidoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            ajustar_item_pago(
                unidade=request.unidade_administrativa,
                pedido_id=pedido_id,
                item_id=item_id,
                ator=request.user,
                entrada=dict(entrada.validated_data),
            )
        except PedidoOperacionalNaoEncontrado as erro:
            raise NotFound from erro
        except PermissaoOperacionalNegada as erro:
            raise PermissionDenied from erro
        except (ItemPedidoInvalido, SelecaoAdicionaisInvalida) as erro:
            raise ValidationError({"item": [str(erro)]}) from erro
        except TransicaoPedidoInvalida as erro:
            raise TransicaoPedidoInvalidaApi from erro
        pedido = consultar_pedido_historico(
            unidade=request.unidade_administrativa, pedido_id=pedido_id
        )
        return Response(self.dados_pedido(pedido))


@method_decorator(never_cache, name="dispatch")
class AceitePedidoAdministrativoView(BaseAdministrativaPedidoView):
    def post(self, request, pedido_id, **_kwargs):
        try:
            pedido = aceitar_pedido(
                pedido_id=pedido_id,
                unidade=request.unidade_administrativa,
                ator=request.user,
            )
        except PedidoOperacionalNaoEncontrado as erro:
            raise NotFound from erro
        except PermissaoOperacionalNegada as erro:
            raise PermissionDenied from erro
        except TransicaoPedidoInvalida as erro:
            raise TransicaoPedidoInvalidaApi from erro
        return Response(self.dados_pedido(pedido))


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
                "pedidos": self.dados_pedido(pedidos, many=True),
                "alertas": alertas_da_fila(request.unidade_administrativa),
            }
        )


@method_decorator(never_cache, name="dispatch")
class HistoricoPedidosAdministrativoView(BaseAdministrativaPedidoView):
    def get(self, request, **_kwargs) -> Response:
        filtro = FiltroHistoricoPedidosSerializer(data=request.query_params)
        filtro.is_valid(raise_exception=True)
        try:
            pagina = consultar_historico_pedidos(
                unidade=request.unidade_administrativa, **filtro.validated_data
            )
        except PeriodoHistoricoInvalido as erro:
            raise ValidationError({"periodo": [str(erro)]}) from erro
        except PaginaHistoricoInvalida as erro:
            raise ValidationError({"pagina": [str(erro)]}) from erro
        return Response(
            {
                "unidade": UnidadeAdministrativaSerializer(
                    request.unidade_administrativa
                ).data,
                "pedidos": ResumoPedidoHistoricoSerializer(
                    pagina.object_list, many=True
                ).data,
                "paginacao": {
                    "pagina": pagina.number,
                    "por_pagina": pagina.paginator.per_page,
                    "total": pagina.paginator.count,
                    "paginas": pagina.paginator.num_pages,
                },
            }
        )


@method_decorator(never_cache, name="dispatch")
class DetalhePedidoHistoricoView(BaseAdministrativaPedidoView):
    def get(self, request, pedido_id: int, **_kwargs) -> Response:
        try:
            pedido = consultar_pedido_historico(
                unidade=request.unidade_administrativa, pedido_id=pedido_id
            )
        except PedidoOperacionalNaoEncontrado as erro:
            raise NotFound from erro
        return Response(
            PedidoHistoricoSerializer(pedido, context={"request": request}).data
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

        return Response(self.dados_pedido(pedido))


@method_decorator(never_cache, name="dispatch")
class DesfazerTransicaoView(BaseAdministrativaPedidoView):
    def post(self, request, pedido_id: int, **_kwargs) -> Response:
        entrada = DesfazerTransicaoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            pedido = desfazer_transicao(
                pedido_id=pedido_id,
                unidade=request.unidade_administrativa,
                evento_id=entrada.validated_data["evento_id"],
                ator=request.user,
            )
        except PedidoOperacionalNaoEncontrado as erro:
            raise NotFound from erro
        except PermissaoOperacionalNegada as erro:
            raise PermissionDenied from erro
        except TransicaoPedidoInvalida as erro:
            raise TransicaoPedidoInvalidaApi from erro
        return Response(self.dados_pedido(pedido))
