from django.http import JsonResponse


def responder_falha_csrf(requisicao, reason="") -> JsonResponse:
    """Mantém falhas de CSRF no mesmo contrato JSON das demais respostas da API."""
    return JsonResponse(
        {
            "erro": {
                "codigo": "CSRF_INVALIDO",
                "mensagem": "Token CSRF ausente ou inválido.",
            }
        },
        status=403,
    )
