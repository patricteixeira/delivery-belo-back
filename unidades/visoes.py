from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from config.respostas import responder_recurso_nao_encontrado

from .serializadores import InformacoesPublicasUnidadeSerializer
from .servicos import RecursoPublicoNaoEncontrado, obter_unidade_publica


@api_view(["GET"])
def detalhar_informacoes_publicas_unidade(
    _request: Request,
    slug_unidade: str,
) -> Response:
    try:
        unidade = obter_unidade_publica(slug_unidade)
    except RecursoPublicoNaoEncontrado:
        return responder_recurso_nao_encontrado()

    return Response(InformacoesPublicasUnidadeSerializer(unidade).data)
