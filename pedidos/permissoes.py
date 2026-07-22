from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission

from .servicos import (
    PermissaoOperacionalNegada,
    UnidadeOperacionalNaoEncontrada,
    obter_unidade_operacional,
)


class AcessoUnidadeAdministrativa(BasePermission):
    """Exige vínculo ativo e disponibiliza a unidade validada para a view."""

    message = "Permissão insuficiente."

    def has_permission(self, request, view) -> bool:
        try:
            unidade = obter_unidade_operacional(
                slug_unidade=view.kwargs["slug_unidade"],
                ator=request.user,
            )
        except UnidadeOperacionalNaoEncontrada as erro:
            raise NotFound from erro
        except PermissaoOperacionalNegada:
            return False

        request.unidade_administrativa = unidade
        return True
