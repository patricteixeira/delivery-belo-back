from decimal import Decimal

from unidades.models import Unidade

from .models import Adicional, Categoria, GrupoAdicional, Produto


class RecursoDeOutraUnidade(ValueError):
    pass


class ValorMonetarioInvalido(ValueError):
    pass


class LimitesDeSelecaoInvalidos(ValueError):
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
