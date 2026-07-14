from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from .serializadores import (
    CategoriaPublicaSerializer,
    ProdutoPublicoSerializer,
    UnidadePublicaSerializer,
)
from .servicos import (
    RecursoPublicoNaoEncontrado,
    consultar_cardapio_publico,
    obter_produto_publico,
)


@api_view(["GET"])
def listar_cardapio_publico(_request: Request, slug_unidade: str) -> Response:
    try:
        unidade, categorias = consultar_cardapio_publico(slug_unidade)
    except RecursoPublicoNaoEncontrado:
        return _responder_recurso_nao_encontrado()

    return Response(
        {
            "unidade": UnidadePublicaSerializer(unidade).data,
            "categorias": CategoriaPublicaSerializer(categorias, many=True).data,
        }
    )


@api_view(["GET"])
def detalhar_produto_publico(
    _request: Request,
    slug_unidade: str,
    produto_id: int,
) -> Response:
    try:
        produto = obter_produto_publico(slug_unidade, produto_id)
    except RecursoPublicoNaoEncontrado:
        return _responder_recurso_nao_encontrado()

    return Response(ProdutoPublicoSerializer(produto).data)


def _responder_recurso_nao_encontrado() -> Response:
    return Response(
        {
            "erro": {
                "codigo": "NAO_ENCONTRADO",
                "mensagem": "Recurso não encontrado.",
            }
        },
        status=404,
    )
