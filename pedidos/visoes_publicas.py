from django.conf import settings
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from clientes.cookies import NOME_COOKIE, aplicar_cookie_cliente
from clientes.servicos import finalizar_compra_com_cliente
from mensagens.cookies import registrar_pedido_no_aparelho
from pagamentos.gateway import GatewayPixIndisponivel
from pagamentos.pagbank import GatewayPagBank
from pagamentos.servicos import (
    PedidoNaoAceitaCobranca,
    consultar_acompanhamento,
    pagar_checkout_pagbank,
    regenerar_pix,
    simular_pagamento,
)
from unidades.servicos import (
    RecursoPublicoNaoEncontrado,
    calcular_aberto_agora,
    obter_unidade_publica,
)

from .rotas_entrega import ServicoDeRotasIndisponivel
from .serializadores_publicos import (
    CheckoutSerializer,
    CotacaoCheckoutSerializer,
    PedidoPublicoSerializer,
)
from .servicos import (
    ConfiguracaoFreteInvalida,
    CupomInvalido,
    DadosClienteInvalidos,
    EnderecoEntregaInvalido,
    ItemPedidoInvalido,
    ItemSolicitado,
    SelecaoAdicionaisInvalida,
    TipoAtendimentoIndisponivel,
    cotar_checkout,
)

ERROS_VALIDACAO = (
    ConfiguracaoFreteInvalida,
    DadosClienteInvalidos,
    EnderecoEntregaInvalido,
    ItemPedidoInvalido,
    SelecaoAdicionaisInvalida,
    TipoAtendimentoIndisponivel,
)


def _verificar_unidade_checkout(slug_unidade):
    permitidas = settings.UNIDADES_CHECKOUT_PUBLICO
    if permitidas and slug_unidade not in permitidas:
        raise RecursoPublicoNaoEncontrado


class LimiteDeCheckout(AnonRateThrottle):
    scope = "checkout"


class LimiteDeCotacaoCheckout(AnonRateThrottle):
    scope = "cotacao_checkout"


@method_decorator(never_cache, name="dispatch")
class BasePedidoPublicoView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)

    def handle_exception(self, exc):
        if isinstance(exc, ERROS_VALIDACAO):
            codigo, mensagem, status = "VALIDACAO", str(exc), 400
        elif isinstance(exc, CupomInvalido):
            codigo, mensagem, status = "CUPOM_INVALIDO", str(exc), 400
        elif isinstance(exc, ServicoDeRotasIndisponivel):
            codigo, mensagem, status = "FRETE_INDISPONIVEL", str(exc), 503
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
        _verificar_unidade_checkout(dados["slug_unidade"])
        if settings.UNIDADES_CHECKOUT_PUBLICO and not dados.get("dados_pagamento"):
            raise ValidationError(
                {"dados_pagamento": "Escolha a forma de pagamento para finalizar."}
            )
        lembrar = dados.pop("lembrar_cliente", None)
        endereco_salvo_id = dados.pop("endereco_salvo_id", None)
        if lembrar is not None:
            SessionAuthentication().enforce_csrf(request)
        dados["itens"] = [ItemSolicitado(**item) for item in dados["itens"]]
        dados_pagamento = dados.get("dados_pagamento")
        cartao = (
            dados_pagamento.pop("cartao_criptografado", "") if dados_pagamento else ""
        )
        gateway = GatewayPagBank() if dados_pagamento else None

        pedido, codigo = finalizar_compra_com_cliente(
            dados,
            lembrar,
            request.COOKIES.get(NOME_COOKIE, ""),
            endereco_salvo_id=endereco_salvo_id,
        )
        if gateway is not None:
            pedido = pagar_checkout_pagbank(pedido, dados_pagamento, cartao, gateway)
        resposta = Response(PedidoPublicoSerializer(pedido).data, status=201)
        aplicar_cookie_cliente(resposta, codigo)
        if pedido.unidade.slug == "bh":
            # Só o aparelho da compra pode pedir o código "Receber no WhatsApp".
            registrar_pedido_no_aparelho(resposta, request, pedido.codigo_publico)
        return resposta


class CotacaoCheckoutView(BasePedidoPublicoView):
    throttle_classes = (LimiteDeCotacaoCheckout,)

    def post(self, request):
        entrada = CotacaoCheckoutSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        dados = dict(entrada.validated_data)
        slug_unidade = dados.pop("slug_unidade")
        _verificar_unidade_checkout(slug_unidade)
        unidade = obter_unidade_publica(slug_unidade)
        if not calcular_aberto_agora(unidade):
            raise TipoAtendimentoIndisponivel(
                "A unidade está fechada para novos pedidos."
            )
        dados["itens"] = [ItemSolicitado(**item) for item in dados["itens"]]
        resumo = cotar_checkout(unidade=unidade, **dados)
        return Response(
            {
                "subtotal": f"{resumo.subtotal:.2f}",
                "desconto": f"{resumo.desconto:.2f}",
                "taxa_entrega": f"{resumo.taxa_entrega:.2f}",
                "total": f"{resumo.total:.2f}",
                "tempo_estimado_min": resumo.tempo_estimado_min,
                "cupom_codigo": resumo.cupom_codigo,
                "desconto_primeira_compra": resumo.desconto_primeira_compra,
            }
        )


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
