import logging

from kombu.exceptions import OperationalError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .gateway import obter_gateway
from .serializadores import EventoPagamentoSerializer
from .tarefas import processar_evento_pagamento

registro = logging.getLogger(__name__)


class WebhookPagamentoView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    parser_classes = (JSONParser,)

    def post(self, request) -> Response:
        if not obter_gateway().verificar_assinatura(request.body, request.headers):
            registro.warning("Webhook de pagamento recusado: assinatura inválida.")
            return Response(
                {
                    "erro": {
                        "codigo": "ASSINATURA_INVALIDA",
                        "mensagem": "Assinatura inválida.",
                    }
                },
                status=401,
            )
        entrada = EventoPagamentoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            processar_evento_pagamento.delay(
                entrada.validated_data["identificador_gateway"]
            )
        except (OperationalError, ConnectionError):
            registro.error("Webhook de pagamento não pôde ser enfileirado.")
            return Response(
                {
                    "erro": {
                        "codigo": "FILA_INDISPONIVEL",
                        "mensagem": "Tente novamente.",
                    }
                },
                status=503,
            )
        return Response({"recebido": True})
