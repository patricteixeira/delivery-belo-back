import re
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import (
    Case,
    Count,
    Exists,
    F,
    OuterRef,
    Prefetch,
    Q,
    QuerySet,
    When,
)
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from unidades.models import Unidade
from unidades.servicos import RecursoPublicoNaoEncontrado, obter_unidade_publica

from .fotos import armazenamento_fotos, criar_miniatura, normalizar_foto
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
                criar_miniatura(armazenamento, chave_nova, conteudo)
            produto.chave_foto = chave_nova
            produto.foto_personalizada = True
            produto.save(
                update_fields=["chave_foto", "foto_personalizada", "atualizado_em"]
            )
            return produto
    except Exception as erro:
        if chave_nova:
            armazenamento.delete("miniaturas/" + chave_nova)
            armazenamento.delete(chave_nova)
        if isinstance(erro, OSError):
            raise ArmazenamentoFotoIndisponivel from erro
        if isinstance(erro, Produto.DoesNotExist):
            raise RecursoCardapioNaoEncontrado from erro
        raise


def abrir_foto_publica(*, slug_unidade, identificador, miniatura=False):
    unidade = obter_unidade_publica(slug_unidade)
    chave = f"envios/{slug_unidade}/{identificador}.webp"
    if not Produto.objetos.por_unidade(unidade).filter(chave_foto=chave).exists():
        raise RecursoPublicoNaoEncontrado
    try:
        arquivos = armazenamento_fotos()
        if miniatura and arquivos.exists("miniaturas/" + chave):
            return arquivos.open("miniaturas/" + chave, "rb")
        return arquivos.open(chave, "rb")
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
    eh_combo: bool = False,
    percentual_desconto_combo: int | None = None,
    selos: list | None = None,
    horarios_disponibilidade: list | None = None,
    preco_promocional: Decimal | None = None,
    horarios_promocao: list | None = None,
) -> Produto:
    _garantir_pertencimento(unidade, categoria, "categoria")
    _garantir_valor_nao_negativo(preco, "preço")
    _validar_promocao(preco, preco_promocional, horarios_promocao)
    _validar_desconto_combo(eh_combo, percentual_desconto_combo, preco)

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
        eh_combo=eh_combo,
        percentual_desconto_combo=percentual_desconto_combo,
        selos=selos or [],
        horarios_disponibilidade=horarios_disponibilidade or [],
        preco_promocional=preco_promocional,
        horarios_promocao=horarios_promocao or [],
    )


def criar_grupo_adicional(
    *,
    unidade: Unidade,
    produto: Produto | None,
    nome: str,
    minimo_selecoes: int,
    maximo_selecoes: int,
    ordem: int = 0,
) -> GrupoAdicional:
    if produto is not None:
        _garantir_pertencimento(unidade, produto, "produto")
    _garantir_limites_selecao(minimo_selecoes, maximo_selecoes)

    return GrupoAdicional.objetos.sem_escopo().create(
        unidade=unidade,
        produto=produto,
        nome=nome,
        minimo_selecoes=minimo_selecoes,
        maximo_selecoes=maximo_selecoes,
        ordem=ordem,
    )


def criar_adicional(
    *,
    unidade: Unidade,
    grupo: GrupoAdicional,
    nome: str,
    acrescimo_preco: Decimal,
    disponivel: bool = True,
    produto_componente: Produto | None = None,
) -> Adicional:
    _garantir_pertencimento(unidade, grupo, "grupo")
    _garantir_valor_nao_negativo(acrescimo_preco, "acréscimo de preço")

    return Adicional.objetos.sem_escopo().create(
        unidade=unidade,
        grupo=grupo,
        nome=nome,
        acrescimo_preco=acrescimo_preco,
        disponivel=disponivel,
        produto_componente=produto_componente,
    )


def _grupos_administrativos_com_opcoes(unidade):
    return (
        GrupoAdicional.objetos.por_unidade(unidade)
        .prefetch_related(
            Prefetch(
                "adicionais",
                queryset=consultar_adicionais_administrativos(unidade),
                to_attr="adicionais_administrativos",
            )
        )
        .order_by("ordem", "nome", "id")
    )


def consultar_modelos_adicionais(unidade):
    return _grupos_administrativos_com_opcoes(unidade).filter(produto__isnull=True)


def consultar_cardapio_administrativo(unidade: Unidade) -> QuerySet[Categoria]:
    """Carrega todos os estados editoriais do cardápio da unidade para o painel."""
    produtos = (
        Produto.objetos.por_unidade(unidade)
        .prefetch_related(
            Prefetch(
                "grupos_adicionais",
                queryset=_grupos_administrativos_com_opcoes(unidade),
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
    return (
        Adicional.objetos.por_unidade(unidade)
        .select_related("produto_componente")
        .order_by("nome", "id")
    )


def criar_categoria_administrativa(*, unidade: Unidade, dados: dict) -> Categoria:
    return _persistir(
        "nome",
        lambda: Categoria.objetos.sem_escopo().create(unidade=unidade, **dados),
    )


@transaction.atomic
def criar_produto_administrativo(*, unidade: Unidade, dados: dict) -> Produto:
    categoria = _obter_recurso(Categoria, unidade, dados.pop("categoria_id"))
    itens = dados.pop("produtos_combo_ids", [])
    produto = _persistir(
        "nome",
        lambda: criar_produto(unidade=unidade, categoria=categoria, **dados),
    )
    if itens:
        _sincronizar_itens_fixos(unidade, produto, itens)
    return produto


def _sincronizar_itens_fixos(unidade: Unidade, combo: Produto, ids: list[int]) -> None:
    produtos = Produto.objetos.por_unidade(unidade).filter(eh_combo=False).in_bulk(ids)
    if not combo.eh_combo or len(produtos) != len(ids):
        raise DadosCardapioInvalidos(
            "produtos_combo_ids",
            "Escolha produtos avulsos diferentes do cardápio desta unidade.",
        )
    grupos = GrupoAdicional.objetos.por_unidade(unidade).filter(produto=combo)
    grupos_existentes = list(grupos.select_for_update())
    grupo = next(
        (atual for atual in grupos_existentes if atual.nome == "Itens do combo"), None
    )
    if grupo is None:
        principais = [
            atual
            for atual in grupos_existentes
            if re.fullmatch(r"Item principal(?: \([0-9]+\))?", atual.nome)
        ]
        if len(principais) == 1:
            grupo = principais[0]
    adicionais = Adicional.objetos.por_unidade(unidade).filter(grupo=grupo)
    existentes = list(adicionais.select_for_update()) if grupo else []
    componentes_existentes = {opcao.produto_componente_id for opcao in existentes}
    if (
        grupo
        and (
            grupo.minimo_selecoes != len(existentes)
            or grupo.maximo_selecoes != len(existentes)
            or None in componentes_existentes
            or len(componentes_existentes) != len(existentes)
        )
    ) or (grupo is None and grupos_existentes):
        raise DadosCardapioInvalidos(
            "produtos_combo_ids",
            "Altere os itens deste combo pelos grupos de escolha.",
        )
    preservados = {
        opcao.produto_componente_id: opcao
        for opcao in existentes
        if opcao.produto_componente_id in produtos
    }
    nomes = [
        preservados[chave].nome if chave in preservados else produtos[chave].nome
        for chave in ids
    ]
    if len(set(nomes)) != len(nomes):
        raise DadosCardapioInvalidos(
            "produtos_combo_ids", "Escolha itens com nomes diferentes."
        )

    if grupo is None:
        grupo = criar_grupo_adicional(
            unidade=unidade,
            produto=combo,
            nome="Itens do combo",
            minimo_selecoes=len(ids),
            maximo_selecoes=len(ids),
        )
    else:
        adicionais.exclude(produto_componente_id__in=ids).delete()
        grupo.minimo_selecoes = grupo.maximo_selecoes = len(ids)
        grupo.save(update_fields=["minimo_selecoes", "maximo_selecoes"])
    for chave in ids:
        if chave in preservados:
            continue
        item = produtos[chave]
        criar_adicional(
            unidade=unidade,
            grupo=grupo,
            nome=item.nome,
            acrescimo_preco=Decimal("0.00"),
            produto_componente=item,
        )


@transaction.atomic
def duplicar_produto_administrativo(
    *, unidade, recurso_id, nome, categoria_id, como_combo
):
    original = _obter_recurso(Produto, unidade, recurso_id)
    destino = _obter_recurso(Categoria, unidade, categoria_id)
    converter = como_combo and not original.eh_combo

    campos_originais = (
        "descricao",
        "preco",
        "chave_foto",
        "foto_personalizada",
        "ordem",
        "disponivel",
        "selos",
        "horarios_disponibilidade",
        "preco_promocional",
        "horarios_promocao",
        "percentual_desconto_combo",
        "informacoes",
    )
    copia = _persistir(
        "nome",
        lambda: Produto.objetos.por_unidade(unidade).create(
            unidade=unidade,
            categoria=destino,
            nome=nome,
            ativo=False,
            eh_combo=original.eh_combo or converter,
            venda_avulsa=original.venda_avulsa or converter,
            **{campo: getattr(original, campo) for campo in campos_originais},
        ),
    )
    grupos = list(_grupos_administrativos_com_opcoes(unidade).filter(produto=original))
    for grupo in grupos:
        novo = criar_grupo_adicional(
            unidade=unidade,
            produto=copia,
            nome=grupo.nome,
            ordem=grupo.ordem,
            minimo_selecoes=grupo.minimo_selecoes,
            maximo_selecoes=grupo.maximo_selecoes,
        )
        Adicional.objetos.por_unidade(unidade).bulk_create(
            [
                Adicional(
                    unidade=unidade,
                    grupo=novo,
                    nome=opcao.nome_exibido,
                    acrescimo_preco=opcao.acrescimo_preco,
                    disponivel=opcao.disponivel,
                    # Um extra pago permanece como extra quando o original vira combo.
                    produto_componente_id=None
                    if converter and opcao.acrescimo_preco
                    else opcao.produto_componente_id,
                )
                for opcao in grupo.adicionais_administrativos
            ]
        )

    if converter:
        existentes = {grupo.nome for grupo in grupos}
        nome_principal = "Item principal"
        sufixo = 2
        while nome_principal in existentes:
            nome_principal = f"Item principal ({sufixo})"
            sufixo += 1
        principal = criar_grupo_adicional(
            unidade=unidade,
            produto=copia,
            nome=nome_principal,
            minimo_selecoes=1,
            maximo_selecoes=1,
        )
        criar_adicional(
            unidade=unidade,
            grupo=principal,
            nome=original.nome,
            acrescimo_preco=Decimal("0.00"),
            produto_componente=original,
        )
    return copia


def criar_grupo_adicional_administrativo(
    *,
    unidade: Unidade,
    dados: dict,
) -> GrupoAdicional:
    produto_id = dados.pop("produto_id")
    produto = _obter_recurso(Produto, unidade, produto_id) if produto_id else None
    _validar_limites_administrativos(dados)
    return _persistir(
        "nome",
        lambda: criar_grupo_adicional(unidade=unidade, produto=produto, **dados),
    )


def criar_adicional_administrativo(*, unidade: Unidade, dados: dict) -> Adicional:
    grupo = _obter_recurso(GrupoAdicional, unidade, dados.pop("grupo_id"))
    _preparar_adicional(unidade, grupo, dados)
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


@transaction.atomic
def alterar_produto_administrativo(
    *, unidade: Unidade, recurso_id: int, dados: dict
) -> Produto:
    itens = dados.pop("produtos_combo_ids", None)
    produto = _obter_recurso(Produto, unidade, recurso_id)
    if itens is not None:
        produto = (
            Produto.objetos.por_unidade(unidade).select_for_update().get(pk=produto.pk)
        )
    if "categoria_id" in dados:
        dados["categoria"] = _obter_recurso(
            Categoria,
            unidade,
            dados.pop("categoria_id"),
        )
    if "preco" in dados:
        _garantir_valor_nao_negativo(dados["preco"], "preço")
    _validar_promocao(
        dados.get("preco", produto.preco),
        dados.get("preco_promocional", produto.preco_promocional),
        dados.get("horarios_promocao", produto.horarios_promocao),
    )
    _validar_desconto_combo(
        dados.get("eh_combo", produto.eh_combo),
        dados.get("percentual_desconto_combo", produto.percentual_desconto_combo),
        dados.get("preco", produto.preco),
    )
    if dados.get("eh_combo") and not produto.eh_combo:
        adicionais = Adicional.objetos.por_unidade(unidade)
        if adicionais.filter(produto_componente=produto).exists():
            raise DadosCardapioInvalidos(
                "eh_combo", "Este produto já é usado como opção em um grupo."
            )
        if adicionais.filter(
            grupo__produto=produto,
            produto_componente__isnull=False,
            acrescimo_preco__gt=0,
        ).exists():
            raise DadosCardapioInvalidos(
                "eh_combo",
                "Retire o acréscimo dos produtos antes de converter em combo.",
            )
    produto = _alterar_recurso(produto, dados, campo_conflito="nome")
    if itens is not None:
        _sincronizar_itens_fixos(unidade, produto, itens)
    return produto


def alterar_grupo_adicional_administrativo(
    *, unidade: Unidade, recurso_id: int, dados: dict
) -> GrupoAdicional:
    grupo = _obter_recurso(GrupoAdicional, unidade, recurso_id)
    if "produto_id" in dados:
        produto_id = dados.pop("produto_id")
        produto = _obter_recurso(Produto, unidade, produto_id) if produto_id else None
        if produto and produto.id != grupo.produto_id:
            opcoes = Adicional.objetos.por_unidade(unidade).filter(
                grupo=grupo, produto_componente__isnull=False
            )
            if opcoes.filter(produto_componente=produto).exists():
                raise DadosCardapioInvalidos(
                    "produto_id",
                    "Um produto não pode ser usado como opção dele próprio.",
                )
            if produto.eh_combo and opcoes.filter(acrescimo_preco__gt=0).exists():
                raise DadosCardapioInvalidos(
                    "produto_id",
                    "Os produtos incluídos em um combo usam o preço total do combo.",
                )
        dados["produto"] = produto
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
    grupo = adicional.grupo
    if "grupo_id" in dados:
        grupo = _obter_recurso(GrupoAdicional, unidade, dados.pop("grupo_id"))
        dados["grupo"] = grupo
    _preparar_adicional(unidade, grupo, dados, adicional)
    if "acrescimo_preco" in dados:
        _garantir_valor_nao_negativo(
            dados["acrescimo_preco"],
            "acréscimo de preço",
        )
    return _alterar_recurso(adicional, dados, campo_conflito="nome")


def _preparar_adicional(unidade, grupo, dados, adicional=None):
    if "produto_componente_id" in dados:
        componente_id = dados.pop("produto_componente_id")
        componente = (
            _obter_recurso(Produto, unidade, componente_id) if componente_id else None
        )
        dados["produto_componente"] = componente
    else:
        componente = adicional.produto_componente if adicional else None
    if componente is None:
        if adicional is None and (
            "nome" not in dados or "acrescimo_preco" not in dados
        ):
            raise DadosCardapioInvalidos(
                "nome", "Informe o nome e o valor do adicional."
            )
        return
    if componente.eh_combo or componente.id == grupo.produto_id:
        raise DadosCardapioInvalidos(
            "produto_componente_id",
            "Escolha um produto avulso diferente do produto deste grupo.",
        )
    dados["nome"] = componente.nome
    valor = dados.get(
        "acrescimo_preco", adicional.acrescimo_preco if adicional else Decimal("0.00")
    )
    if grupo.produto_id and grupo.produto.eh_combo and valor != 0:
        raise DadosCardapioInvalidos(
            "acrescimo_preco",
            "O valor dos produtos incluídos faz parte do preço do combo.",
        )
    dados["acrescimo_preco"] = valor


def _validar_desconto_combo(eh_combo, percentual, preco):
    if percentual is not None and (not eh_combo or preco != 0):
        raise DadosCardapioInvalidos(
            "percentual_desconto_combo",
            "O desconto sobre os itens exige um combo sem preço fixo.",
        )


def _validar_promocao(preco, preco_promocional, horarios_promocao):
    if preco_promocional is not None and not 0 <= preco_promocional < preco:
        raise DadosCardapioInvalidos(
            "preco_promocional", "Informe um valor menor que o preço regular."
        )
    if horarios_promocao and preco_promocional is None:
        raise DadosCardapioInvalidos(
            "horarios_promocao",
            "Informe o preço da promoção para definir seus horários.",
        )


@transaction.atomic
def replicar_grupo_adicional(*, unidade, recurso_id, produtos_ids):
    modelo = (
        GrupoAdicional.objetos.por_unidade(unidade)
        .select_for_update()
        .filter(pk=recurso_id, produto__isnull=True)
        .first()
    )
    if modelo is None:
        raise RecursoCardapioNaoEncontrado
    ids = set(produtos_ids)
    produtos = list(
        Produto.objetos.por_unidade(unidade)
        .filter(pk__in=ids)
        .order_by("pk")
        .select_for_update()
    )
    if len(produtos) != len(ids):
        raise RecursoCardapioNaoEncontrado
    opcoes = list(consultar_adicionais_administrativos(unidade).filter(grupo=modelo))
    if not opcoes:
        raise DadosCardapioInvalidos(
            "produtos_ids", "Cadastre ao menos uma opção no modelo."
        )
    criados = 0
    for produto in produtos:
        if any(opcao.produto_componente_id == produto.id for opcao in opcoes):
            raise DadosCardapioInvalidos(
                "produtos_ids", "Um produto não pode ser usado como opção dele próprio."
            )
        if produto.eh_combo and any(
            opcao.produto_componente_id and opcao.acrescimo_preco for opcao in opcoes
        ):
            raise DadosCardapioInvalidos(
                "produtos_ids",
                "Os produtos incluídos em um combo usam o preço total do combo.",
            )
        grupo, criado = GrupoAdicional.objetos.por_unidade(unidade).get_or_create(
            produto=produto,
            nome=modelo.nome,
            defaults={
                "unidade": unidade,
                "minimo_selecoes": modelo.minimo_selecoes,
                "maximo_selecoes": modelo.maximo_selecoes,
                "ordem": modelo.ordem,
            },
        )
        if criado:
            Adicional.objetos.por_unidade(unidade).bulk_create(
                [
                    Adicional(
                        unidade=unidade,
                        grupo=grupo,
                        nome=opcao.nome,
                        acrescimo_preco=opcao.acrescimo_preco,
                        disponivel=opcao.disponivel,
                        produto_componente_id=opcao.produto_componente_id,
                    )
                    for opcao in opcoes
                ]
            )
            criados += 1
    return {"criados": criados, "existentes": len(produtos) - criados}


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
    agora = timezone.localtime(timezone.now(), ZoneInfo(unidade.fuso_horario))
    produtos_publicos = _produtos_publicos_da_unidade(unidade, agora).prefetch_related(
        Prefetch(
            "grupos_adicionais",
            queryset=_grupos_publicos_da_unidade(unidade, agora),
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


def _grupos_publicos_da_unidade(unidade, agora) -> QuerySet[GrupoAdicional]:
    adicionais_publicos = _adicionais_publicos(unidade, agora).select_related(
        "produto_componente"
    )
    return (
        GrupoAdicional.objetos.por_unidade(unidade)
        .filter(pk__in=adicionais_publicos.order_by().values("grupo_id"))
        .prefetch_related(
            Prefetch(
                "adicionais",
                queryset=adicionais_publicos,
                to_attr="adicionais_publicos",
            )
        )
    )


def _grupos_com_preco_pendente(unidade):
    adicionais = Adicional.objetos.por_unidade(unidade).filter(
        exige_preco=True, acrescimo_preco=0
    )
    return (
        GrupoAdicional.objetos.por_unidade(unidade)
        .filter(pk__in=adicionais.order_by().values("grupo_id"))
        .prefetch_related(
            Prefetch("adicionais", queryset=adicionais, to_attr="adicionais_sem_preco")
        )
    )


def nomes_de_produtos_publicos(unidade, identificadores):
    agora = timezone.localtime(timezone.now(), ZoneInfo(unidade.fuso_horario))
    return dict(
        _produtos_publicos_da_unidade(unidade, agora)
        .filter(categoria__ativo=True, id__in=identificadores)
        .values_list("id", "nome")
    )


def obter_produto_publico(
    slug_unidade: str, produto_id: int, *, incluir_adicionais_sem_preco: bool = False
) -> Produto:
    unidade = obter_unidade_publica(slug_unidade)
    agora = timezone.localtime(timezone.now(), ZoneInfo(unidade.fuso_horario))
    produtos_publicos = (
        _produtos_publicos_da_unidade(unidade, agora)
        .filter(
            categoria__ativo=True,
        )
        .select_related("categoria")
        .prefetch_related(
            Prefetch(
                "grupos_adicionais",
                queryset=_grupos_publicos_da_unidade(unidade, agora),
                to_attr="grupos_publicos",
            )
        )
    )

    if incluir_adicionais_sem_preco:
        produtos_publicos = produtos_publicos.prefetch_related(
            Prefetch(
                "grupos_adicionais",
                queryset=_grupos_com_preco_pendente(unidade),
                to_attr="grupos_com_preco_pendente",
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
    percentual = produto.percentual_desconto_combo
    if percentual is not None:
        return _preco_minimo_combo_percentual(produto, percentual)
    minimo = produto.preco_vigente
    for grupo in produto.grupos_publicos:
        precos = sorted(a.acrescimo_preco for a in grupo.adicionais_publicos)
        minimo += sum(precos[: grupo.minimo_selecoes], start=Decimal("0.00"))
    return minimo


def preco_base_combo_percentual(opcoes, percentual):
    preco_avulso = sum(
        (opcao.preco_avulso for opcao in opcoes if opcao.preco_avulso is not None),
        start=Decimal("0.00"),
    )
    return (preco_avulso * (100 - percentual) / 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def _preco_minimo_combo_percentual(produto, percentual):
    def valor_com_opcoes(opcoes):
        return preco_base_combo_percentual(opcoes, percentual) + sum(
            opcao.acrescimo_preco for opcao in opcoes
        )

    def custo(opcao):
        base = opcao.preco_avulso or Decimal("0.00")
        return opcao.acrescimo_preco + base * (100 - percentual) / 100

    escolhas = [
        sorted(grupo.adicionais_publicos, key=custo)[: grupo.minimo_selecoes]
        for grupo in produto.grupos_publicos
    ]
    opcoes = [opcao for grupo in escolhas for opcao in grupo]
    if any(opcao.preco_avulso is not None for opcao in opcoes):
        return valor_com_opcoes(opcoes)

    alternativas = []
    for grupo, selecionadas in zip(produto.grupos_publicos, escolhas, strict=True):
        componentes = (
            opcao
            for opcao in grupo.adicionais_publicos
            if opcao.preco_avulso is not None
        )
        componente = min(componentes, key=custo, default=None)
        if componente is not None:
            restantes = [opcao for opcao in opcoes if opcao not in selecionadas[-1:]]
            alternativas.append(valor_com_opcoes([*restantes, componente]))
    return min(alternativas, default=None)


def _no_horario(campo, agora):
    horario_atual = agora.strftime("%H:%M")
    criterio = Q(**{campo: []})
    for indice in range(7):
        chave = f"{campo}__{indice}"
        criterio |= Q(
            **{
                f"{chave}__dia_semana": agora.weekday(),
                f"{chave}__abre__lte": horario_atual,
                f"{chave}__fecha__gt": horario_atual,
            }
        )
    return criterio


def _opcao_disponivel(unidade, agora, prefixo=""):
    componente = f"{prefixo}produto_componente__"
    ativo = Q(
        **{
            f"{componente}unidade": unidade,
            f"{componente}ativo": True,
            f"{componente}disponivel": True,
            f"{componente}eh_combo": False,
            f"{componente}categoria__ativo": True,
        }
    )
    sem_preco = Q(**{f"{prefixo}exige_preco": True, f"{prefixo}acrescimo_preco": 0})
    return (
        Q(**{f"{prefixo}disponivel": True, f"{prefixo}unidade": unidade})
        & ~sem_preco
        & (
            Q(**{f"{componente}isnull": True})
            | (ativo & _no_horario(f"{componente}horarios_disponibilidade", agora))
        )
    )


def _adicionais_publicos(unidade, agora):
    return (
        Adicional.objetos.por_unidade(unidade)
        .filter(_opcao_disponivel(unidade, agora))
        .annotate(preco_avulso=_expressao_preco_vigente(agora, "produto_componente__"))
    )


def _expressao_preco_vigente(agora, prefixo=""):
    return Case(
        When(
            Q(**{f"{prefixo}preco_promocional__isnull": False})
            & _no_horario(f"{prefixo}horarios_promocao", agora),
            then=F(f"{prefixo}preco_promocional"),
        ),
        default=F(f"{prefixo}preco"),
    )


def _produtos_publicos_da_unidade(unidade, agora) -> QuerySet[Produto]:
    grupos_inviaveis = (
        GrupoAdicional.objetos.por_unidade(unidade)
        .filter(
            produto_id=OuterRef("pk"),
            minimo_selecoes__gt=0,
        )
        .annotate(
            quantidade_adicionais_disponiveis=Count(
                "adicionais",
                filter=_opcao_disponivel(unidade, agora, "adicionais__"),
            )
        )
        .filter(
            quantidade_adicionais_disponiveis__lt=F("minimo_selecoes"),
        )
    )
    return (
        Produto.objetos.por_unidade(unidade)
        .filter(
            _no_horario("horarios_disponibilidade", agora), ativo=True, disponivel=True
        )
        .exclude(Exists(grupos_inviaveis))
        .filter(
            Q(eh_combo=False)
            | Exists(
                _adicionais_publicos(unidade, agora).filter(
                    grupo__produto_id=OuterRef("pk"),
                    produto_componente__isnull=False,
                )
            )
        )
        .annotate(preco_vigente=_expressao_preco_vigente(agora))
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
