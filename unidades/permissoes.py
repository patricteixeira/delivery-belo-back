from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission

from .servicos import (
    PAPEIS_OPERACIONAIS_UNIDADE,
    PermissaoUnidadeNegada,
    UnidadeAdministrativaNaoEncontrada,
    obter_unidade_administrativa,
)


class AcessoUnidadeAdministrativa(BasePermission):
    """Exige vínculo ativo no papel declarado pela view administrativa."""

    message = "Permissão insuficiente."

    def has_permission(self, request, view) -> bool:
        papeis_permitidos = getattr(
            view,
            "papeis_unidade_permitidos",
            PAPEIS_OPERACIONAIS_UNIDADE,
        )
        try:
            unidade = obter_unidade_administrativa(
                slug_unidade=view.kwargs["slug_unidade"],
                ator=request.user,
                papeis_permitidos=papeis_permitidos,
            )
        except UnidadeAdministrativaNaoEncontrada as erro:
            raise NotFound from erro
        except PermissaoUnidadeNegada:
            return False

        request.unidade_administrativa = unidade
        return True
