from dataclasses import dataclass
from datetime import timedelta

from django.contrib.auth import authenticate, login, logout
from django.http import HttpRequest

from unidades.models import VinculoUsuarioUnidade

from .models import Usuario


class CredenciaisInvalidas(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class UsuarioSessao:
    id: int
    nome_usuario: str
    nome_completo: str
    email: str


@dataclass(frozen=True, slots=True)
class UnidadeSessao:
    id: int
    nome: str
    slug: str
    papel: str


@dataclass(frozen=True, slots=True)
class ContextoSessao:
    usuario: UsuarioSessao
    unidades: tuple[UnidadeSessao, ...]


def autenticar_usuario(
    *,
    requisicao: HttpRequest,
    identificador: str,
    senha: str,
) -> Usuario:
    usuario = authenticate(
        requisicao,
        username=identificador.strip(),
        password=senha,
    )
    if usuario is None:
        raise CredenciaisInvalidas("Credenciais inválidas.")

    login(requisicao, usuario)
    if usuario.groups.filter(name="Sessão da cozinha").exists():
        requisicao.session.set_expiry(timedelta(days=30))
    else:
        requisicao.session.set_expiry(None)
    return usuario


def encerrar_sessao(requisicao: HttpRequest) -> None:
    logout(requisicao)


def construir_contexto_sessao(usuario: Usuario) -> ContextoSessao:
    vinculos = (
        VinculoUsuarioUnidade.objects.filter(
            usuario=usuario,
            ativo=True,
            unidade__ativo=True,
        )
        .select_related("unidade")
        .order_by("unidade__nome", "unidade_id")
    )
    unidades = tuple(
        UnidadeSessao(
            id=vinculo.unidade_id,
            nome=vinculo.unidade.nome,
            slug=vinculo.unidade.slug,
            papel=vinculo.papel,
        )
        for vinculo in vinculos
    )
    return ContextoSessao(
        usuario=UsuarioSessao(
            id=usuario.id,
            nome_usuario=usuario.username,
            nome_completo=usuario.get_full_name(),
            email=usuario.email,
        ),
        unidades=unidades,
    )
