from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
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

from .models import PERCENTUAL_CUPOM_PRIMEIRA_COMPRA, CupomPromocional, Unidade
from .permissoes import AcessoUnidadeAdministrativa
from .serializadores import (
    ConfiguracaoEntregaAdministrativaSerializer,
    ConfiguracaoProducaoSerializer,
    CupomPrimeiraCompraSerializer,
    CupomPromocionalSerializer,
    InformacoesPublicasUnidadeSerializer,
    PausaCardapioSerializer,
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
    alterar_pausa_cardapio,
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


@method_decorator(never_cache, name="dispatch")
class PausaCardapioView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)

    def get(self, request, **_kwargs):
        return Response(PausaCardapioSerializer(request.unidade_administrativa).data)

    def patch(self, request, **_kwargs):
        entrada = PausaCardapioSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        unidade = alterar_pausa_cardapio(
            unidade=request.unidade_administrativa, **entrada.validated_data
        )
        return Response(PausaCardapioSerializer(unidade).data)


@api_view(["GET"])
@never_cache
def listar_unidades_publicas(_request: Request) -> Response:
    unidades = Unidade.objects.filter(ativo=True).order_by("nome")

    return Response(
        {"unidades": UnidadePublicaResumoSerializer(unidades, many=True).data}
    )


@api_view(["GET"])
@never_cache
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
class CupomPromocionalView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)
    papeis_unidade_permitidos = PAPEIS_GESTAO_UNIDADE

    def get(self, request, **_kwargs):
        cupons = CupomPromocional.objetos.por_unidade(request.unidade_administrativa)
        return Response(CupomPromocionalSerializer(cupons, many=True).data)

    def post(self, request, **_kwargs):
        entrada = CupomPromocionalSerializer(data=request.data)
        self._salvar(entrada, unidade=request.unidade_administrativa)
        return Response(entrada.data, status=201)

    def patch(self, request, cupom_id, **_kwargs):
        cupons = CupomPromocional.objetos.por_unidade(request.unidade_administrativa)
        cupom = get_object_or_404(cupons, pk=cupom_id)
        entrada = CupomPromocionalSerializer(cupom, data=request.data, partial=True)
        self._salvar(entrada)
        return Response(entrada.data)

    @staticmethod
    def _salvar(entrada, **atributos):
        entrada.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                entrada.save(**atributos)
        except IntegrityError as erro:
            raise ValidationError(
                {"codigo": "Esse código já existe na unidade."}
            ) from erro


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
