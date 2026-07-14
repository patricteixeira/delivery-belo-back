from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from config.respostas import responder_recurso_nao_encontrado
from unidades.servicos import RecursoPublicoNaoEncontrado

from .serializadores import (
    CategoriaPublicaSerializer,
    ProdutoPublicoSerializer,
    UnidadePublicaSerializer,
)
from .servicos import consultar_cardapio_publico, obter_produto_publico


@api_view(["GET"])
def listar_cardapio_publico(_request: Request, slug_unidade: str) -> Response:
    try:
        unidade, categorias = consultar_cardapio_publico(slug_unidade)
    except RecursoPublicoNaoEncontrado:
        return responder_recurso_nao_encontrado()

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
        return responder_recurso_nao_encontrado()

    return Response(ProdutoPublicoSerializer(produto).data)
