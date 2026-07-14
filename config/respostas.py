from rest_framework.response import Response


def responder_recurso_nao_encontrado() -> Response:
    return Response(
        {
            "erro": {
                "codigo": "NAO_ENCONTRADO",
                "mensagem": "Recurso não encontrado.",
            }
        },
        status=404,
    )
