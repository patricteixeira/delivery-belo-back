from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from pagamentos.gateway import GatewayPixIndisponivel
from pagamentos.servicos import (
    PedidoNaoAceitaCobranca,
    consultar_acompanhamento,
    realizar_checkout,
    regenerar_pix,
    simular_pagamento,
)
from unidades.servicos import RecursoPublicoNaoEncontrado

from .serializadores_publicos import CheckoutSerializer, PedidoPublicoSerializer
from .servicos import (
    ConfiguracaoFreteInvalida,
    DadosClienteInvalidos,
    EnderecoEntregaInvalido,
    ItemPedidoInvalido,
    ItemSolicitado,
    SelecaoAdicionaisInvalida,
    TipoAtendimentoIndisponivel,
)

ERROS_VALIDACAO = (
    ConfiguracaoFreteInvalida,
    DadosClienteInvalidos,
    EnderecoEntregaInvalido,
    ItemPedidoInvalido,
    SelecaoAdicionaisInvalida,
    TipoAtendimentoIndisponivel,
)


class LimiteDeCheckout(AnonRateThrottle):
    scope = "checkout"


@method_decorator(never_cache, name="dispatch")
class BasePedidoPublicoView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)

    def handle_exception(self, exc):
        if isinstance(exc, ERROS_VALIDACAO):
            codigo, mensagem, status = "VALIDACAO", str(exc), 400
        elif isinstance(exc, RecursoPublicoNaoEncontrado):
            codigo, mensagem, status = "NAO_ENCONTRADO", "Recurso não encontrado.", 404
        elif isinstance(exc, PedidoNaoAceitaCobranca):
            codigo, mensagem, status = "TRANSICAO_INVALIDA", str(exc), 409
        elif isinstance(exc, GatewayPixIndisponivel):
            codigo, mensagem, status = (
                "PAGAMENTO_INDISPONIVEL",
                "Não foi possível gerar a cobrança agora.",
                503,
            )
        else:
            return super().handle_exception(exc)
        return Response(
            {"erro": {"codigo": codigo, "mensagem": mensagem}}, status=status
        )


class CheckoutPublicoView(BasePedidoPublicoView):
    throttle_classes = (LimiteDeCheckout,)

    def post(self, request):
        entrada = CheckoutSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        dados = dict(entrada.validated_data)
        dados["itens"] = [ItemSolicitado(**item) for item in dados["itens"]]
        pedido = realizar_checkout(**dados)
        return Response(PedidoPublicoSerializer(pedido).data, status=201)


class AcompanhamentoPublicoView(BasePedidoPublicoView):
    def get(self, request, codigo_publico, slug_unidade=None):
        pedido = consultar_acompanhamento(codigo_publico, slug_unidade=slug_unidade)
        return Response(PedidoPublicoSerializer(pedido).data)


class PagamentoPublicoView(BasePedidoPublicoView):
    throttle_classes = (LimiteDeCheckout,)

    def post(self, request, codigo_publico):
        pedido = regenerar_pix(codigo_publico)
        return Response(PedidoPublicoSerializer(pedido).data, status=201)


class SimulacaoPagamentoView(BasePedidoPublicoView):
    throttle_classes = (LimiteDeCheckout,)

    def post(self, request, slug_unidade, codigo_publico):
        pedido = simular_pagamento(
            slug_unidade=slug_unidade, codigo_publico=codigo_publico
        )
        return Response(PedidoPublicoSerializer(pedido).data)
