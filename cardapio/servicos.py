from decimal import Decimal
from uuid import uuid4

from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, F, OuterRef, Prefetch, Q, QuerySet
from django.db.models.deletion import ProtectedError

from unidades.models import Unidade
from unidades.servicos import RecursoPublicoNaoEncontrado, obter_unidade_publica

from .fotos import armazenamento_fotos, normalizar_foto
from .models import Adicional, Categoria, GrupoAdicional, Produto


class FotoAlteradaPorOutroOperador(ValueError):
    pass


class ArmazenamentoFotoIndisponivel(OSError):
    pass


def alterar_foto_produto(*, unidade, recurso_id, chave_foto_atual, foto=None):
    if unidade.slug != "bh":
        raise RecursoCardapioNaoEncontrado
    obter_produto_administrativo(unidade=unidade, recurso_id=recurso_id)
    try:
        conteudo = normalizar_foto(foto) if foto is not None else None
    except ValueError as erro:
        raise DadosCardapioInvalidos("foto", str(erro)) from erro
    armazenamento = armazenamento_fotos()
    chave_nova = ""
    try:
        with transaction.atomic():
            produto = (
                Produto.objetos.por_unidade(unidade)
                .select_for_update()
                .get(pk=recurso_id)
            )
            if produto.chave_foto != chave_foto_atual:
                raise FotoAlteradaPorOutroOperador
            if conteudo is not None:
                chave_nova = armazenamento.save(
                    f"envios/{unidade.slug}/{uuid4().hex}.webp", ContentFile(conteudo)
                )
            produto.chave_foto = chave_nova
            produto.foto_personalizada = True
            produto.save(
                update_fields=["chave_foto", "foto_personalizada", "atualizado_em"]
            )
            return produto
    except Exception as erro:
        if chave_nova:
            armazenamento.delete(chave_nova)
        if isinstance(erro, OSError):
            raise ArmazenamentoFotoIndisponivel from erro
        if isinstance(erro, Produto.DoesNotExist):
            raise RecursoCardapioNaoEncontrado from erro
        raise


def abrir_foto_publica(*, slug_unidade, identificador):
    unidade = obter_unidade_publica(slug_unidade)
    chave = f"envios/{slug_unidade}/{identificador}.webp"
    if not Produto.objetos.por_unidade(unidade).filter(chave_foto=chave).exists():
        raise RecursoPublicoNaoEncontrado
    try:
        return armazenamento_fotos().open(chave, "rb")
    except FileNotFoundError as erro:
        raise RecursoPublicoNaoEncontrado from erro


class RecursoDeOutraUnidade(ValueError):
    pass


class ValorMonetarioInvalido(ValueError):
    pass


class LimitesDeSelecaoInvalidos(ValueError):
    pass


class RecursoCardapioNaoEncontrado(LookupError):
    pass


class DadosCardapioInvalidos(ValueError):
    def __init__(self, campo: str, mensagem: str) -> None:
        self.campo = campo
        super().__init__(mensagem)


class RecursoCardapioEmUso(ValueError):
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


def consultar_cardapio_administrativo(unidade: Unidade) -> QuerySet[Categoria]:
    """Carrega todos os estados editoriais do cardápio da unidade para o painel."""
    adicionais = Adicional.objetos.por_unidade(unidade).order_by("nome", "id")
    grupos = (
        GrupoAdicional.objetos.por_unidade(unidade)
        .prefetch_related(
            Prefetch(
                "adicionais",
                queryset=adicionais,
                to_attr="adicionais_administrativos",
            )
        )
        .order_by("nome", "id")
    )
    produtos = (
        Produto.objetos.por_unidade(unidade)
        .prefetch_related(
            Prefetch(
                "grupos_adicionais",
                queryset=grupos,
                to_attr="grupos_adicionais_administrativos",
            )
        )
        .order_by("ordem", "nome", "id")
    )
    return (
        Categoria.objetos.por_unidade(unidade)
        .prefetch_related(
            Prefetch(
                "produtos",
                queryset=produtos,
                to_attr="produtos_administrativos",
            )
        )
        .order_by("ordem", "nome", "id")
    )


def consultar_categorias_administrativas(unidade: Unidade) -> QuerySet[Categoria]:
    return Categoria.objetos.por_unidade(unidade).order_by("ordem", "nome", "id")


def consultar_produtos_administrativos(unidade: Unidade) -> QuerySet[Produto]:
    return Produto.objetos.por_unidade(unidade).order_by("ordem", "nome", "id")


def consultar_grupos_adicionais_administrativos(
    unidade: Unidade,
) -> QuerySet[GrupoAdicional]:
    return GrupoAdicional.objetos.por_unidade(unidade).order_by("nome", "id")


def consultar_adicionais_administrativos(unidade: Unidade) -> QuerySet[Adicional]:
    return Adicional.objetos.por_unidade(unidade).order_by("nome", "id")


def criar_categoria_administrativa(*, unidade: Unidade, dados: dict) -> Categoria:
    return _persistir(
        "nome",
        lambda: Categoria.objetos.sem_escopo().create(unidade=unidade, **dados),
    )


def criar_produto_administrativo(*, unidade: Unidade, dados: dict) -> Produto:
    categoria = _obter_recurso(Categoria, unidade, dados.pop("categoria_id"))
    return _persistir(
        "nome",
        lambda: criar_produto(unidade=unidade, categoria=categoria, **dados),
    )


def criar_grupo_adicional_administrativo(
    *,
    unidade: Unidade,
    dados: dict,
) -> GrupoAdicional:
    produto = _obter_recurso(Produto, unidade, dados.pop("produto_id"))
    _validar_limites_administrativos(dados)
    return _persistir(
        "nome",
        lambda: criar_grupo_adicional(unidade=unidade, produto=produto, **dados),
    )


def criar_adicional_administrativo(*, unidade: Unidade, dados: dict) -> Adicional:
    grupo = _obter_recurso(GrupoAdicional, unidade, dados.pop("grupo_id"))
    return _persistir(
        "nome",
        lambda: criar_adicional(unidade=unidade, grupo=grupo, **dados),
    )


def obter_categoria_administrativa(*, unidade: Unidade, recurso_id: int) -> Categoria:
    return _obter_recurso(Categoria, unidade, recurso_id)


def obter_produto_administrativo(*, unidade: Unidade, recurso_id: int) -> Produto:
    return _obter_recurso(Produto, unidade, recurso_id)


def obter_grupo_adicional_administrativo(
    *, unidade: Unidade, recurso_id: int
) -> GrupoAdicional:
    return _obter_recurso(GrupoAdicional, unidade, recurso_id)


def obter_adicional_administrativo(*, unidade: Unidade, recurso_id: int) -> Adicional:
    return _obter_recurso(Adicional, unidade, recurso_id)


def alterar_categoria_administrativa(
    *, unidade: Unidade, recurso_id: int, dados: dict
) -> Categoria:
    categoria = _obter_recurso(Categoria, unidade, recurso_id)
    return _alterar_recurso(categoria, dados, campo_conflito="nome")


def alterar_produto_administrativo(
    *, unidade: Unidade, recurso_id: int, dados: dict
) -> Produto:
    produto = _obter_recurso(Produto, unidade, recurso_id)
    if "categoria_id" in dados:
        dados["categoria"] = _obter_recurso(
            Categoria,
            unidade,
            dados.pop("categoria_id"),
        )
    if "preco" in dados:
        _garantir_valor_nao_negativo(dados["preco"], "preço")
    return _alterar_recurso(produto, dados, campo_conflito="nome")


def alterar_grupo_adicional_administrativo(
    *, unidade: Unidade, recurso_id: int, dados: dict
) -> GrupoAdicional:
    grupo = _obter_recurso(GrupoAdicional, unidade, recurso_id)
    if "produto_id" in dados:
        dados["produto"] = _obter_recurso(
            Produto,
            unidade,
            dados.pop("produto_id"),
        )
    candidatos = {
        "minimo_selecoes": dados.get("minimo_selecoes", grupo.minimo_selecoes),
        "maximo_selecoes": dados.get("maximo_selecoes", grupo.maximo_selecoes),
    }
    _validar_limites_administrativos(candidatos)
    return _alterar_recurso(grupo, dados, campo_conflito="nome")


def alterar_adicional_administrativo(
    *, unidade: Unidade, recurso_id: int, dados: dict
) -> Adicional:
    adicional = _obter_recurso(Adicional, unidade, recurso_id)
    if "grupo_id" in dados:
        dados["grupo"] = _obter_recurso(
            GrupoAdicional,
            unidade,
            dados.pop("grupo_id"),
        )
    if "acrescimo_preco" in dados:
        _garantir_valor_nao_negativo(
            dados["acrescimo_preco"],
            "acréscimo de preço",
        )
    return _alterar_recurso(adicional, dados, campo_conflito="nome")


def remover_categoria_administrativa(*, unidade: Unidade, recurso_id: int) -> None:
    _remover_recurso(_obter_recurso(Categoria, unidade, recurso_id))


def remover_produto_administrativo(*, unidade: Unidade, recurso_id: int) -> None:
    _remover_recurso(_obter_recurso(Produto, unidade, recurso_id))


def remover_grupo_adicional_administrativo(
    *, unidade: Unidade, recurso_id: int
) -> None:
    _remover_recurso(_obter_recurso(GrupoAdicional, unidade, recurso_id))


def remover_adicional_administrativo(*, unidade: Unidade, recurso_id: int) -> None:
    _remover_recurso(_obter_recurso(Adicional, unidade, recurso_id))


def consultar_cardapio_publico(
    slug_unidade: str,
) -> tuple[Unidade, QuerySet[Categoria]]:
    unidade = obter_unidade_publica(slug_unidade)
    produtos_publicos = _produtos_publicos_da_unidade(unidade).prefetch_related(
        Prefetch(
            "grupos_adicionais",
            queryset=_grupos_publicos_da_unidade(unidade),
            to_attr="grupos_publicos",
        )
    )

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


def _grupos_publicos_da_unidade(unidade: Unidade) -> QuerySet[GrupoAdicional]:
    adicionais_publicos = Adicional.objetos.por_unidade(unidade).filter(disponivel=True)
    return (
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


def obter_produto_publico(slug_unidade: str, produto_id: int) -> Produto:
    unidade = obter_unidade_publica(slug_unidade)
    produtos_publicos = (
        _produtos_publicos_da_unidade(unidade)
        .filter(
            categoria__ativo=True,
        )
        .select_related("categoria")
        .prefetch_related(
            Prefetch(
                "grupos_adicionais",
                queryset=_grupos_publicos_da_unidade(unidade),
                to_attr="grupos_publicos",
            )
        )
    )

    try:
        return produtos_publicos.get(id=produto_id)
    except Produto.DoesNotExist as erro:
        raise RecursoPublicoNaoEncontrado from erro


def preco_minimo_publico(produto: Produto) -> Decimal | None:
    """Menor montagem válida com os adicionais públicos, sem alterar o preço-base."""
    if not produto.venda_avulsa:
        return None
    minimo = produto.preco
    for grupo in produto.grupos_publicos:
        precos = sorted(a.acrescimo_preco for a in grupo.adicionais_publicos)
        minimo += sum(precos[: grupo.minimo_selecoes], start=Decimal("0.00"))
    return minimo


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


def _obter_recurso(modelo, unidade: Unidade, recurso_id: int):
    try:
        return modelo.objetos.por_unidade(unidade).get(id=recurso_id)
    except modelo.DoesNotExist as erro:
        raise RecursoCardapioNaoEncontrado from erro


def _persistir(campo_conflito: str, operacao):
    try:
        with transaction.atomic():
            return operacao()
    except IntegrityError as erro:
        raise DadosCardapioInvalidos(
            campo_conflito,
            "Já existe um recurso com esses dados nesta unidade.",
        ) from erro


def _alterar_recurso(recurso, dados: dict, *, campo_conflito: str):
    for campo, valor in dados.items():
        setattr(recurso, campo, valor)

    def salvar():
        recurso.save(update_fields=(*dados.keys(), "atualizado_em"))
        return recurso

    return _persistir(campo_conflito, salvar)


def _remover_recurso(recurso) -> None:
    try:
        recurso.delete()
    except ProtectedError as erro:
        raise RecursoCardapioEmUso from erro


def _validar_limites_administrativos(dados: dict) -> None:
    try:
        _garantir_limites_selecao(
            dados["minimo_selecoes"],
            dados["maximo_selecoes"],
        )
    except LimitesDeSelecaoInvalidos as erro:
        raise DadosCardapioInvalidos("maximo_selecoes", str(erro)) from erro
