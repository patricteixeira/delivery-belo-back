from datetime import date

from django.core.paginator import InvalidPage
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from pedidos.visoes import BaseAdministrativaPedidoView

from .servicos import consultar_eventos


class FiltrosAuditoria(serializers.Serializer):
    pagina = serializers.IntegerField(min_value=1, default=1)
    ator = serializers.CharField(max_length=150, required=False)
    acao = serializers.ChoiceField(
        choices=[
            "criacao",
            "alteracao",
            "exclusao",
            "emissao_link",
            "alteracao_foto",
            "remocao_foto",
            "configuracao_acesso",
            "estorno",
        ],
        required=False,
    )
    inicio = serializers.DateField(required=False)
    fim = serializers.DateField(required=False)

    def validate(self, dados):
        if dados.get("fim") == date.max or (
            dados.get("inicio") and dados.get("fim") and dados["inicio"] > dados["fim"]
        ):
            raise serializers.ValidationError("Período inválido.")
        return dados


@method_decorator(never_cache, name="dispatch")
class AuditoriaAdministrativaView(BaseAdministrativaPedidoView):
    papeis_unidade_permitidos = frozenset({"admin_geral"})

    def get(self, request, slug_unidade):
        if slug_unidade != "bh":
            raise NotFound
        filtros = FiltrosAuditoria(data=request.query_params)
        filtros.is_valid(raise_exception=True)
        try:
            pagina = consultar_eventos(
                unidade=request.unidade_administrativa, **filtros.validated_data
            )
        except InvalidPage as erro:
            raise ValidationError({"pagina": "Página inválida."}) from erro
        return Response(
            {
                "eventos": [
                    {
                        "id": evento.id,
                        "criado_em": evento.criado_em,
                        "ator": evento.ator,
                        "acao": evento.acao,
                        "recurso": evento.recurso,
                        "recurso_id": evento.recurso_id,
                        "antes": evento.antes,
                        "depois": evento.depois,
                    }
                    for evento in pagina
                ],
                "paginacao": {
                    "pagina": pagina.number,
                    "paginas": pagina.paginator.num_pages,
                    "total": pagina.paginator.count,
                },
            }
        )
