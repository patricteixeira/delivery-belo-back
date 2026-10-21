from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework.response import Response

from clientes.visoes import LimiteDeCliente
from pedidos.visoes_publicas import BasePedidoPublicoView

from .servicos import PedidoJaVinculado, gerar_codigo_vinculo


@method_decorator(csrf_protect, name="dispatch")
class VinculoWhatsappView(BasePedidoPublicoView):
    throttle_classes = (LimiteDeCliente,)

    def post(self, request, slug_unidade, codigo_publico):
        try:
            resultado = gerar_codigo_vinculo(
                slug_unidade=slug_unidade, codigo_publico=codigo_publico
            )
        except PedidoJaVinculado as erro:
            return Response(
                {"erro": {"codigo": "TRANSICAO_INVALIDA", "mensagem": str(erro)}},
                status=409,
            )
        resposta = Response(resultado, status=201)
        resposta["Cache-Control"] = "private, no-store"
        return resposta
