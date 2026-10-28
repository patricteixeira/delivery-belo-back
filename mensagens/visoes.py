import hmac
import logging

from django.conf import settings
from django.http import HttpResponse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from kombu.exceptions import OperationalError
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from clientes.visoes import LimiteDeCliente
from pedidos.visoes import BaseAdministrativaPedidoView
from pedidos.visoes_publicas import BasePedidoPublicoView
from unidades.servicos import PAPEIS_GESTAO_UNIDADE

from .canal import CanalWhatsappIndisponivel, obter_canal
from .cookies import ler_pedidos_do_aparelho
from .servicos import (
    PedidoJaVinculado,
    VinculoForaDoAparelho,
    consultar_conversa_simulada,
    gerar_codigo_vinculo,
    simular_mensagem_cliente,
)
from .tarefas import processar_webhook_whatsapp

registro = logging.getLogger(__name__)


def _erro(codigo: str, mensagem: str, status: int) -> Response:
    return Response({"erro": {"codigo": codigo, "mensagem": mensagem}}, status=status)


class WebhookWhatsappView(APIView):
    """Responde na hora e enfileira; não toca no banco de domínio."""

    authentication_classes = ()
    permission_classes = (AllowAny,)
    parser_classes = (JSONParser,)

    def get(self, request) -> HttpResponse:
        # Verificação feita uma vez pela Meta ao cadastrar o webhook.
        token = settings.TOKEN_VERIFICACAO_WHATSAPP
        recebido = request.query_params.get("hub.verify_token", "")
        if (
            request.query_params.get("hub.mode") != "subscribe"
            or not token
            or not hmac.compare_digest(recebido, token)
        ):
            return HttpResponse(status=403)
        return HttpResponse(
            request.query_params.get("hub.challenge", ""), content_type="text/plain"
        )

    def post(self, request) -> Response:
        try:
            canal = obter_canal()
        except CanalWhatsappIndisponivel:
            return _erro("BOT_DESLIGADO", "O bot de WhatsApp está desligado.", 503)
        assinatura = request.headers.get("X-Hub-Signature-256", "")
        if not canal.verificar_assinatura(request.body, assinatura):
            registro.warning("Webhook do WhatsApp recusado: assinatura inválida.")
            return _erro("ASSINATURA_INVALIDA", "Assinatura inválida.", 401)
        try:
            processar_webhook_whatsapp.delay(request.data)
        except (OperationalError, ConnectionError):
            registro.error("Webhook do WhatsApp não pôde ser enfileirado.")
            return _erro("FILA_INDISPONIVEL", "Tente novamente.", 503)
        registro.info("Webhook do WhatsApp validado e enfileirado.")
        return Response({"recebido": True})


@method_decorator(csrf_protect, name="dispatch")
class VinculoWhatsappView(BasePedidoPublicoView):
    throttle_classes = (LimiteDeCliente,)

    def post(self, request, slug_unidade, codigo_publico):
        try:
            resultado = gerar_codigo_vinculo(
                slug_unidade=slug_unidade,
                codigo_publico=codigo_publico,
                pedidos_do_aparelho=ler_pedidos_do_aparelho(request),
            )
        except VinculoForaDoAparelho as erro:
            return _erro("SEM_PERMISSAO", str(erro), 403)
        except PedidoJaVinculado as erro:
            return _erro("TRANSICAO_INVALIDA", str(erro), 409)
        resposta = Response(resultado, status=201)
        resposta["Cache-Control"] = "private, no-store"
        return resposta


class SimulacaoMensagemSerializer(serializers.Serializer):
    numero = serializers.RegexField(r"^[+\d\s().-]{10,24}$", max_length=24)
    texto = serializers.CharField(allow_blank=True, max_length=4096)


@method_decorator(never_cache, name="dispatch")
class SimuladorWhatsappView(BaseAdministrativaPedidoView):
    """Conversa de teste com o bot, só enquanto o canal é o falso."""

    papeis_unidade_permitidos = PAPEIS_GESTAO_UNIDADE

    def _unidade(self, request):
        unidade = request.unidade_administrativa
        if settings.CANAL_WHATSAPP != "falso" or unidade.slug != "bh":
            raise NotFound
        return unidade

    def get(self, request, **_kwargs) -> Response:
        unidade = self._unidade(request)
        mensagens = consultar_conversa_simulada(
            unidade=unidade, numero=request.query_params.get("numero", "")
        )
        return Response({"mensagens": mensagens})

    def post(self, request, **_kwargs) -> Response:
        unidade = self._unidade(request)
        entrada = SimulacaoMensagemSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        simular_mensagem_cliente(unidade=unidade, **entrada.validated_data)
        mensagens = consultar_conversa_simulada(
            unidade=unidade, numero=entrada.validated_data["numero"]
        )
        return Response({"mensagens": mensagens}, status=201)
