from django.db import OperationalError, connection
from django.http import HttpRequest, JsonResponse


def informar_saude(_request: HttpRequest) -> JsonResponse:
    banco_dados_disponivel = _banco_dados_esta_disponivel()

    return JsonResponse(
        {
            "estado": "ok" if banco_dados_disponivel else "indisponivel",
            "banco_dados": banco_dados_disponivel,
        },
        status=200 if banco_dados_disponivel else 503,
    )


def _banco_dados_esta_disponivel() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except OperationalError:
        return False

    return True
