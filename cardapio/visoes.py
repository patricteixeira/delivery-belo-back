from django.http import FileResponse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from config.excecoes import RecursoEmUsoApi
from config.respostas import responder_recurso_nao_encontrado
from contas.autenticacao import AutenticacaoSessao
from unidades.permissoes import AcessoUnidadeAdministrativa
from unidades.servicos import (
    PAPEIS_GESTAO_UNIDADE,
    PAPEIS_OPERACIONAIS_UNIDADE,
    RecursoPublicoNaoEncontrado,
)

from .serializadores import (
    AdicionalAdministrativoSerializer,
    CategoriaAdministrativaSerializer,
    CategoriaNoCardapioAdministrativoSerializer,
    CategoriaPublicaSerializer,
    DisponibilidadeProdutoSerializer,
    DuplicarProdutoSerializer,
    FotoProdutoSerializer,
    GrupoAdicionalAdministrativoSerializer,
    GrupoNoCardapioAdministrativoSerializer,
    ProdutoAdministrativoSerializer,
    ProdutoPublicoSerializer,
    RemocaoFotoProdutoSerializer,
    ReplicarGrupoAdicionalSerializer,
    UnidadeCardapioAdministrativoSerializer,
    UnidadePublicaSerializer,
)
from .servicos import (
    ArmazenamentoFotoIndisponivel,
    DadosCardapioInvalidos,
    FotoAlteradaPorOutroOperador,
    RecursoCardapioEmUso,
    RecursoCardapioNaoEncontrado,
    abrir_foto_publica,
    alterar_adicional_administrativo,
    alterar_categoria_administrativa,
    alterar_foto_produto,
    alterar_grupo_adicional_administrativo,
    alterar_produto_administrativo,
    consultar_adicionais_administrativos,
    consultar_cardapio_administrativo,
    consultar_cardapio_publico,
    consultar_categorias_administrativas,
    consultar_grupos_adicionais_administrativos,
    consultar_modelos_adicionais,
    consultar_produtos_administrativos,
    criar_adicional_administrativo,
    criar_categoria_administrativa,
    criar_grupo_adicional_administrativo,
    criar_produto_administrativo,
    duplicar_produto_administrativo,
    obter_adicional_administrativo,
    obter_categoria_administrativa,
    obter_grupo_adicional_administrativo,
    obter_produto_administrativo,
    obter_produto_publico,
    remover_adicional_administrativo,
    remover_categoria_administrativa,
    remover_grupo_adicional_administrativo,
    remover_produto_administrativo,
    replicar_grupo_adicional,
)


@api_view(["GET"])
def listar_cardapio_publico(request: Request, slug_unidade: str) -> Response:
    try:
        unidade, categorias = consultar_cardapio_publico(slug_unidade)
    except RecursoPublicoNaoEncontrado:
        return responder_recurso_nao_encontrado()

    return Response(
        {
            "unidade": UnidadePublicaSerializer(unidade).data,
            "categorias": CategoriaPublicaSerializer(
                categorias,
                many=True,
                context={
                    "incluir_opcoes": request.query_params.get("incluir_opcoes") == "1"
                },
            ).data,
        }
    )


@api_view(["GET"])
def detalhar_produto_publico(
    _request: Request,
    slug_unidade: str,
    produto_id: int,
) -> Response:
    try:
        produto = obter_produto_publico(
            slug_unidade, produto_id, incluir_adicionais_sem_preco=True
        )
    except RecursoPublicoNaoEncontrado:
        return responder_recurso_nao_encontrado()

    return Response(ProdutoPublicoSerializer(produto).data)


@method_decorator(never_cache, name="dispatch")
class BaseCardapioAdministrativoView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)
    papeis_unidade_permitidos = PAPEIS_GESTAO_UNIDADE

    def _executar(self, operacao, **argumentos):
        try:
            return operacao(
                unidade=self.request.unidade_administrativa,
                **argumentos,
            )
        except RecursoCardapioNaoEncontrado as erro:
            raise NotFound from erro
        except DadosCardapioInvalidos as erro:
            raise ValidationError({erro.campo: [str(erro)]}) from erro
        except RecursoCardapioEmUso as erro:
            raise RecursoEmUsoApi from erro


class CardapioAdministrativoView(BaseCardapioAdministrativoView):
    def get(self, request, **_kwargs) -> Response:
        unidade = request.unidade_administrativa
        dados = {
            "unidade": UnidadeCardapioAdministrativoSerializer(unidade).data,
            "categorias": CategoriaNoCardapioAdministrativoSerializer(
                consultar_cardapio_administrativo(unidade),
                many=True,
            ).data,
        }
        if self.papeis_unidade_permitidos == PAPEIS_GESTAO_UNIDADE:
            modelos = GrupoNoCardapioAdministrativoSerializer(
                consultar_modelos_adicionais(unidade), many=True
            ).data
            if modelos:
                dados["modelos_adicionais"] = modelos
        return Response(dados)


class DisponibilidadeCardapioView(CardapioAdministrativoView):
    papeis_unidade_permitidos = PAPEIS_OPERACIONAIS_UNIDADE


class DisponibilidadeProdutoView(BaseCardapioAdministrativoView):
    papeis_unidade_permitidos = PAPEIS_OPERACIONAIS_UNIDADE

    def patch(self, request, recurso_id, **_kwargs):
        entrada = DisponibilidadeProdutoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        produto = self._executar(
            alterar_produto_administrativo,
            recurso_id=recurso_id,
            dados=dict(entrada.validated_data),
        )
        return Response(ProdutoAdministrativoSerializer(produto).data)


class ColecaoCardapioAdministrativaView(BaseCardapioAdministrativoView):
    serializer_class = None
    consultar = None
    criar = None

    def get(self, request, **_kwargs) -> Response:
        recursos = self.consultar(request.unidade_administrativa)
        return Response(self.serializer_class(recursos, many=True).data)

    def post(self, request, **_kwargs) -> Response:
        entrada = self.serializer_class(data=request.data)
        entrada.is_valid(raise_exception=True)
        recurso = self._executar(self.criar, dados=dict(entrada.validated_data))
        return Response(self.serializer_class(recurso).data, status=201)


class DetalheCardapioAdministrativoView(BaseCardapioAdministrativoView):
    serializer_class = None
    obter = None
    alterar = None
    remover = None

    def get(self, _request, recurso_id: int, **_kwargs) -> Response:
        recurso = self._executar(self.obter, recurso_id=recurso_id)
        return Response(self.serializer_class(recurso).data)

    def patch(self, request, recurso_id: int, **_kwargs) -> Response:
        entrada = self.serializer_class(
            data=request.data,
            partial=True,
        )
        entrada.is_valid(raise_exception=True)
        recurso = self._executar(
            self.alterar,
            recurso_id=recurso_id,
            dados=dict(entrada.validated_data),
        )
        return Response(self.serializer_class(recurso).data)

    def delete(self, _request, recurso_id: int, **_kwargs) -> Response:
        self._executar(self.remover, recurso_id=recurso_id)
        return Response(status=204)


class CategoriasAdministrativasView(ColecaoCardapioAdministrativaView):
    serializer_class = CategoriaAdministrativaSerializer
    consultar = staticmethod(consultar_categorias_administrativas)
    criar = staticmethod(criar_categoria_administrativa)


class CategoriaAdministrativaView(DetalheCardapioAdministrativoView):
    serializer_class = CategoriaAdministrativaSerializer
    obter = staticmethod(obter_categoria_administrativa)
    alterar = staticmethod(alterar_categoria_administrativa)
    remover = staticmethod(remover_categoria_administrativa)


class ProdutosAdministrativosView(ColecaoCardapioAdministrativaView):
    serializer_class = ProdutoAdministrativoSerializer
    consultar = staticmethod(consultar_produtos_administrativos)
    criar = staticmethod(criar_produto_administrativo)


class ProdutoAdministrativoView(DetalheCardapioAdministrativoView):
    serializer_class = ProdutoAdministrativoSerializer
    obter = staticmethod(obter_produto_administrativo)
    alterar = staticmethod(alterar_produto_administrativo)
    remover = staticmethod(remover_produto_administrativo)


class DuplicarProdutoView(BaseCardapioAdministrativoView):
    def post(self, request, recurso_id, **_kwargs):
        entrada = DuplicarProdutoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        copia = self._executar(
            duplicar_produto_administrativo,
            recurso_id=recurso_id,
            **entrada.validated_data,
        )
        return Response(ProdutoAdministrativoSerializer(copia).data, status=201)


class FotoProdutoAdministrativaView(BaseCardapioAdministrativoView):
    parser_classes = (MultiPartParser, JSONParser)

    def handle_exception(self, erro):
        if isinstance(
            erro, (FotoAlteradaPorOutroOperador, ArmazenamentoFotoIndisponivel)
        ):
            traduzido = APIException()
            traduzido.status_code = (
                409 if isinstance(erro, FotoAlteradaPorOutroOperador) else 503
            )
            return super().handle_exception(traduzido)
        return super().handle_exception(erro)

    def post(self, request, recurso_id, **_kwargs):
        entrada = FotoProdutoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        produto = self._executar(
            alterar_foto_produto, recurso_id=recurso_id, **entrada.validated_data
        )
        return Response(ProdutoAdministrativoSerializer(produto).data)

    def delete(self, request, recurso_id, **_kwargs):
        entrada = RemocaoFotoProdutoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        produto = self._executar(
            alterar_foto_produto, recurso_id=recurso_id, **entrada.validated_data
        )
        return Response(ProdutoAdministrativoSerializer(produto).data)


@api_view(["GET"])
def servir_foto_publica(request, slug_unidade, identificador):
    try:
        arquivo = abrir_foto_publica(
            slug_unidade=slug_unidade,
            identificador=identificador,
            miniatura=request.query_params.get("miniatura") == "1",
        )
    except RecursoPublicoNaoEncontrado:
        return responder_recurso_nao_encontrado()
    resposta = FileResponse(arquivo, content_type="image/webp")
    resposta["Cache-Control"] = "public, max-age=3600"
    resposta["X-Content-Type-Options"] = "nosniff"
    return resposta


class GruposAdicionaisAdministrativosView(ColecaoCardapioAdministrativaView):
    serializer_class = GrupoAdicionalAdministrativoSerializer
    consultar = staticmethod(consultar_grupos_adicionais_administrativos)
    criar = staticmethod(criar_grupo_adicional_administrativo)


class GrupoAdicionalAdministrativoView(DetalheCardapioAdministrativoView):
    serializer_class = GrupoAdicionalAdministrativoSerializer
    obter = staticmethod(obter_grupo_adicional_administrativo)
    alterar = staticmethod(alterar_grupo_adicional_administrativo)
    remover = staticmethod(remover_grupo_adicional_administrativo)


class ReplicarGrupoAdicionalView(BaseCardapioAdministrativoView):
    def post(self, request, recurso_id, **_kwargs):
        entrada = ReplicarGrupoAdicionalSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        return Response(
            self._executar(
                replicar_grupo_adicional,
                recurso_id=recurso_id,
                **entrada.validated_data,
            )
        )


class AdicionaisAdministrativosView(ColecaoCardapioAdministrativaView):
    serializer_class = AdicionalAdministrativoSerializer
    consultar = staticmethod(consultar_adicionais_administrativos)
    criar = staticmethod(criar_adicional_administrativo)


class AdicionalAdministrativoView(DetalheCardapioAdministrativoView):
    serializer_class = AdicionalAdministrativoSerializer
    obter = staticmethod(obter_adicional_administrativo)
    alterar = staticmethod(alterar_adicional_administrativo)
    remover = staticmethod(remover_adicional_administrativo)
