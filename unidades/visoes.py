from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from config.respostas import responder_recurso_nao_encontrado
from contas.autenticacao import AutenticacaoSessao

from .models import PERCENTUAL_CUPOM_PRIMEIRA_COMPRA, Unidade
from .permissoes import AcessoUnidadeAdministrativa
from .serializadores import (
    ConfiguracaoEntregaAdministrativaSerializer,
    ConfiguracaoProducaoSerializer,
    CupomPrimeiraCompraSerializer,
    InformacoesPublicasUnidadeSerializer,
    PerfilPublicoAdministrativoSerializer,
    UnidadePublicaResumoSerializer,
)
from .servicos import (
    PAPEIS_GESTAO_UNIDADE,
    ConfiguracaoEntregaInvalida,
    PerfilPublicoInvalido,
    PermissaoUnidadeNegada,
    RecursoPublicoNaoEncontrado,
    alterar_configuracao_entrega,
    alterar_configuracao_producao,
    alterar_perfil_publico,
    obter_unidade_publica,
)


@method_decorator(never_cache, name="dispatch")
class ConfiguracaoProducaoView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)

    def get(self, request, **_kwargs):
        return Response(
            ConfiguracaoProducaoSerializer(request.unidade_administrativa).data
        )

    def patch(self, request, **_kwargs):
        entrada = ConfiguracaoProducaoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            unidade = alterar_configuracao_producao(
                unidade=request.unidade_administrativa,
                ator=request.user,
                alteracoes=entrada.validated_data,
            )
        except PermissaoUnidadeNegada as erro:
            raise PermissionDenied from erro
        return Response(ConfiguracaoProducaoSerializer(unidade).data)


@api_view(["GET"])
def listar_unidades_publicas(_request: Request) -> Response:
    unidades = Unidade.objects.filter(ativo=True).order_by("nome")

    return Response(
        {"unidades": UnidadePublicaResumoSerializer(unidades, many=True).data}
    )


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


@method_decorator(never_cache, name="dispatch")
class ConfiguracaoEntregaAdministrativaView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)
    papeis_unidade_permitidos = PAPEIS_GESTAO_UNIDADE

    def get(self, request, **_kwargs) -> Response:
        return Response(
            ConfiguracaoEntregaAdministrativaSerializer(
                request.unidade_administrativa
            ).data
        )

    def patch(self, request, **_kwargs) -> Response:
        entrada = ConfiguracaoEntregaAdministrativaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            unidade = alterar_configuracao_entrega(
                unidade=request.unidade_administrativa,
                alteracoes=entrada.validated_data,
            )
        except ConfiguracaoEntregaInvalida as erro:
            raise ValidationError({erro.campo: [str(erro)]}) from erro

        return Response(ConfiguracaoEntregaAdministrativaSerializer(unidade).data)


@method_decorator(never_cache, name="dispatch")
class CupomPrimeiraCompraView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)
    papeis_unidade_permitidos = PAPEIS_GESTAO_UNIDADE

    def get(self, request, **_kwargs):
        return Response(
            {
                "codigo": request.unidade_administrativa.codigo_cupom_primeira_compra,
                "percentual": PERCENTUAL_CUPOM_PRIMEIRA_COMPRA,
            }
        )

    def patch(self, request, **_kwargs):
        entrada = CupomPrimeiraCompraSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        unidade = request.unidade_administrativa
        unidade.codigo_cupom_primeira_compra = entrada.validated_data["codigo"]
        unidade.save(update_fields=["codigo_cupom_primeira_compra", "atualizado_em"])
        return self.get(request)


@method_decorator(never_cache, name="dispatch")
class PerfilPublicoAdministrativoView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)
    papeis_unidade_permitidos = PAPEIS_GESTAO_UNIDADE

    def get(self, request, **_kwargs) -> Response:
        return Response(
            PerfilPublicoAdministrativoSerializer(request.unidade_administrativa).data
        )

    def patch(self, request, **_kwargs) -> Response:
        entrada = PerfilPublicoAdministrativoSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            unidade = alterar_perfil_publico(
                unidade=request.unidade_administrativa,
                alteracoes=entrada.validated_data,
            )
        except PerfilPublicoInvalido as erro:
            raise ValidationError({erro.campo: [str(erro)]}) from erro

        return Response(PerfilPublicoAdministrativoSerializer(unidade).data)
