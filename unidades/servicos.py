from .models import Unidade


class RecursoPublicoNaoEncontrado(LookupError):
    pass


def obter_unidade_publica(slug_unidade: str) -> Unidade:
    try:
        return Unidade.objects.get(slug=slug_unidade, ativo=True)
    except Unidade.DoesNotExist as erro:
        raise RecursoPublicoNaoEncontrado from erro
