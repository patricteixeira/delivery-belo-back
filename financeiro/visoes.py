from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from contas.autenticacao import AutenticacaoSessao
from unidades.permissoes import AcessoUnidadeAdministrativa
from unidades.servicos import PermissaoUnidadeNegada, papeis_financeiros_unidade

from .serializadores import PeriodoFinanceiroSerializador
from .servicos import PeriodoFinanceiroInvalido, comparar_unidades, consultar_financeiro


def _consultar(servico, request, **contexto):
    serializador = PeriodoFinanceiroSerializador(data=request.query_params)
    serializador.is_valid(raise_exception=True)
    try:
        return Response(servico(**contexto, **serializador.validated_data))
    except PeriodoFinanceiroInvalido as erro:
        raise ValidationError({"periodo": str(erro)}) from erro
    except PermissaoUnidadeNegada as erro:
        raise PermissionDenied from erro


@method_decorator(never_cache, name="dispatch")
class FinanceiroUnidadeView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated, AcessoUnidadeAdministrativa)

    @property
    def papeis_unidade_permitidos(self):
        return papeis_financeiros_unidade(self.kwargs["slug_unidade"])

    def get(self, request, slug_unidade):
        return _consultar(
            consultar_financeiro, request, unidade=request.unidade_administrativa
        )


@method_decorator(never_cache, name="dispatch")
class ComparativoFinanceiroView(APIView):
    authentication_classes = (AutenticacaoSessao,)
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        return _consultar(comparar_unidades, request, ator=request.user)
