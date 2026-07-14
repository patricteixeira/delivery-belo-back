from decimal import Decimal

from django.db.models import Count, Exists, F, OuterRef, Prefetch, Q, QuerySet

from unidades.models import Unidade

from .models import Adicional, Categoria, GrupoAdicional, Produto


class RecursoDeOutraUnidade(ValueError):
    pass


class ValorMonetarioInvalido(ValueError):
    pass


class LimitesDeSelecaoInvalidos(ValueError):
    pass


class RecursoPublicoNaoEncontrado(LookupError):
    pass


def criar_produto(
    *,
    unidade: Unidade,
    categoria: Categoria,
    nome: str,
    descricao: str,
    preco: Decimal,
    ordem: int = 0,
    chave_foto: str = "",
    ativo: bool = True,
    disponivel: bool = True,
) -> Produto:
    _garantir_pertencimento(unidade, categoria, "categoria")
    _garantir_valor_nao_negativo(preco, "preço")

    # O escopo global é deliberado: a unidade já foi exigida e validada na entrada.
    return Produto.objetos.sem_escopo().create(
        unidade=unidade,
        categoria=categoria,
        nome=nome,
        descricao=descricao,
        preco=preco,
        ordem=ordem,
        chave_foto=chave_foto,
        ativo=ativo,
        disponivel=disponivel,
    )


def criar_grupo_adicional(
    *,
    unidade: Unidade,
    produto: Produto,
    nome: str,
    minimo_selecoes: int,
    maximo_selecoes: int,
) -> GrupoAdicional:
    _garantir_pertencimento(unidade, produto, "produto")
    _garantir_limites_selecao(minimo_selecoes, maximo_selecoes)

    return GrupoAdicional.objetos.sem_escopo().create(
        unidade=unidade,
        produto=produto,
        nome=nome,
        minimo_selecoes=minimo_selecoes,
        maximo_selecoes=maximo_selecoes,
    )


def criar_adicional(
    *,
    unidade: Unidade,
    grupo: GrupoAdicional,
    nome: str,
    acrescimo_preco: Decimal,
    disponivel: bool = True,
) -> Adicional:
    _garantir_pertencimento(unidade, grupo, "grupo")
    _garantir_valor_nao_negativo(acrescimo_preco, "acréscimo de preço")

    return Adicional.objetos.sem_escopo().create(
        unidade=unidade,
        grupo=grupo,
        nome=nome,
        acrescimo_preco=acrescimo_preco,
        disponivel=disponivel,
    )


def consultar_cardapio_publico(
    slug_unidade: str,
) -> tuple[Unidade, QuerySet[Categoria]]:
    unidade = _obter_unidade_publica(slug_unidade)
    produtos_publicos = _produtos_publicos_da_unidade(unidade)

    # O queryset explícito preserva o escopo também durante o prefetch do Django.
    categorias = (
        Categoria.objetos.por_unidade(unidade)
        .filter(
            ativo=True,
            id__in=produtos_publicos.order_by().values("categoria_id"),
        )
        .prefetch_related(
            Prefetch(
                "produtos",
                queryset=produtos_publicos,
                to_attr="produtos_publicos",
            )
        )
    )
    return unidade, categorias


def obter_produto_publico(slug_unidade: str, produto_id: int) -> Produto:
    unidade = _obter_unidade_publica(slug_unidade)
    adicionais_publicos = Adicional.objetos.por_unidade(unidade).filter(disponivel=True)
    grupos_publicos = (
        GrupoAdicional.objetos.por_unidade(unidade)
        .filter(
            adicionais__unidade=unidade,
            adicionais__disponivel=True,
        )
        .distinct()
        .prefetch_related(
            Prefetch(
                "adicionais",
                queryset=adicionais_publicos,
                to_attr="adicionais_publicos",
            )
        )
    )
    produtos_publicos = (
        _produtos_publicos_da_unidade(unidade)
        .filter(
            categoria__ativo=True,
        )
        .select_related("categoria")
        .prefetch_related(
            Prefetch(
                "grupos_adicionais",
                queryset=grupos_publicos,
                to_attr="grupos_publicos",
            )
        )
    )

    try:
        return produtos_publicos.get(id=produto_id)
    except Produto.DoesNotExist as erro:
        raise RecursoPublicoNaoEncontrado from erro


def _produtos_publicos_da_unidade(unidade: Unidade) -> QuerySet[Produto]:
    grupos_inviaveis = (
        GrupoAdicional.objetos.por_unidade(unidade)
        .filter(
            produto_id=OuterRef("pk"),
            minimo_selecoes__gt=0,
        )
        .annotate(
            quantidade_adicionais_disponiveis=Count(
                "adicionais",
                filter=Q(
                    adicionais__unidade=unidade,
                    adicionais__disponivel=True,
                ),
            )
        )
        .filter(
            quantidade_adicionais_disponiveis__lt=F("minimo_selecoes"),
        )
    )
    return (
        Produto.objetos.por_unidade(unidade)
        .filter(ativo=True, disponivel=True)
        .annotate(possui_grupo_inviavel=Exists(grupos_inviaveis))
        .filter(possui_grupo_inviavel=False)
    )


def _obter_unidade_publica(slug_unidade: str) -> Unidade:
    try:
        return Unidade.objects.get(slug=slug_unidade, ativo=True)
    except Unidade.DoesNotExist as erro:
        raise RecursoPublicoNaoEncontrado from erro


def _garantir_pertencimento(unidade: Unidade, recurso, nome_recurso: str) -> None:
    if recurso.unidade_id != unidade.id:
        raise RecursoDeOutraUnidade(
            f"O recurso {nome_recurso} não pertence à unidade informada."
        )


def _garantir_valor_nao_negativo(valor: Decimal, nome_campo: str) -> None:
    if valor < Decimal("0.00"):
        raise ValorMonetarioInvalido(f"O campo {nome_campo} não pode ser negativo.")


def _garantir_limites_selecao(
    minimo_selecoes: int,
    maximo_selecoes: int,
) -> None:
    if minimo_selecoes < 0 or maximo_selecoes < 1:
        raise LimitesDeSelecaoInvalidos(
            "Os limites de seleção devem ser números não negativos e o máximo deve "
            "ser pelo menos um."
        )

    if minimo_selecoes > maximo_selecoes:
        raise LimitesDeSelecaoInvalidos(
            "O mínimo de seleções não pode ser maior que o máximo."
        )
