"""Semeadura do cardápio das casas a partir de um arquivo de dados versionado.

O arquivo `dados/cardapio_belo_cafe.json` é a cópia do cardápio publicado de cada
casa. A semeadura reconcilia: o que está no arquivo passa a existir na unidade, o
que não está mais nele sai. Pedidos antigos não se perdem — `ItemPedido` guarda
nome e preço em snapshot e aponta para o produto com `SET_NULL`.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.db import transaction

from unidades.models import Unidade

from .models import Adicional, Categoria, GrupoAdicional, Produto

CAMINHO_CARDAPIO_BELO_CAFE = (
    Path(__file__).resolve().parent / "dados" / "cardapio_belo_cafe.json"
)


class UnidadeDoCardapioNaoEncontrada(LookupError):
    pass


class _SimulacaoConcluida(Exception):
    """Interrompe a transação da simulação para que nada seja gravado."""


@dataclass
class ResumoSemeadura:
    slug_unidade: str
    categorias_criadas: int = 0
    categorias_atualizadas: int = 0
    categorias_removidas: int = 0
    produtos_criados: int = 0
    produtos_atualizados: int = 0
    produtos_removidos: int = 0
    grupos_criados: int = 0
    grupos_atualizados: int = 0
    grupos_removidos: int = 0
    adicionais_criados: int = 0
    adicionais_atualizados: int = 0
    adicionais_removidos: int = 0

    def descrever(self) -> str:
        return (
            f"{self.slug_unidade}: "
            f"categorias +{self.categorias_criadas} "
            f"~{self.categorias_atualizadas} -{self.categorias_removidas} | "
            f"produtos +{self.produtos_criados} "
            f"~{self.produtos_atualizados} -{self.produtos_removidos} | "
            f"grupos +{self.grupos_criados} "
            f"~{self.grupos_atualizados} -{self.grupos_removidos} | "
            f"adicionais +{self.adicionais_criados} "
            f"~{self.adicionais_atualizados} -{self.adicionais_removidos}"
        )


def ler_cardapio_do_belo_cafe(caminho: Path | None = None) -> dict[str, Any]:
    """Lê o cardápio copiado das casas, sem tocar no banco."""
    with open(caminho or CAMINHO_CARDAPIO_BELO_CAFE, encoding="utf-8") as arquivo:
        return json.load(arquivo)


def semear_cardapio(
    cardapio: dict[str, Any],
    *,
    apenas_simular: bool = False,
) -> list[ResumoSemeadura]:
    """Deixa o cardápio de cada unidade igual ao descrito em `cardapio`."""
    resumos: list[ResumoSemeadura] = []
    try:
        with transaction.atomic():
            for descricao in cardapio["unidades"]:
                unidade = _obter_unidade(descricao["slug"])
                resumos.append(_semear_unidade(unidade, descricao))
            if apenas_simular:
                raise _SimulacaoConcluida
    except _SimulacaoConcluida:
        pass
    return resumos


def _obter_unidade(slug: str) -> Unidade:
    try:
        return Unidade.objects.get(slug=slug)
    except Unidade.DoesNotExist as erro:
        raise UnidadeDoCardapioNaoEncontrada(
            f"Nenhuma unidade com o slug {slug!r}. Crie a unidade antes de semear."
        ) from erro


def _semear_unidade(unidade: Unidade, descricao: dict[str, Any]) -> ResumoSemeadura:
    resumo = ResumoSemeadura(slug_unidade=unidade.slug)
    categorias = descricao["categorias"]

    _podar_produtos(unidade, categorias, resumo)
    _podar_categorias(unidade, categorias, resumo)

    vigentes, criadas, atualizadas = _aplicar(
        existentes=_por_nome(Categoria.objetos.por_unidade(unidade)),
        desejados={categoria["nome"]: categoria for categoria in categorias},
        criar=lambda nome, dados: Categoria.objetos.sem_escopo().create(
            unidade=unidade,
            nome=nome,
            ordem=dados["ordem"],
            ativo=dados.get("ativo", True),
        ),
        campos=lambda dados: {
            "ordem": dados["ordem"],
            "ativo": dados.get("ativo", True),
        },
    )
    resumo.categorias_criadas += criadas
    resumo.categorias_atualizadas += atualizadas

    for categoria in categorias:
        _semear_produtos(unidade, vigentes[categoria["nome"]], categoria, resumo)

    return resumo


def _podar_produtos(
    unidade: Unidade,
    categorias: list[dict[str, Any]],
    resumo: ResumoSemeadura,
) -> None:
    """Remove produtos ausentes do cardápio; grupos e adicionais caem em cascata."""
    desejados = {
        (categoria["nome"], nome)
        for categoria in categorias
        for produto in categoria["produtos"]
        for nome in (produto["nome"], produto.get("nome_anterior", produto["nome"]))
    }
    for produto in Produto.objetos.por_unidade(unidade).select_related("categoria"):
        if (produto.categoria.nome, produto.nome) not in desejados:
            produto.delete()
            resumo.produtos_removidos += 1


def _podar_categorias(
    unidade: Unidade,
    categorias: list[dict[str, Any]],
    resumo: ResumoSemeadura,
) -> None:
    desejadas = {categoria["nome"] for categoria in categorias}
    for categoria in Categoria.objetos.por_unidade(unidade):
        if categoria.nome not in desejadas:
            categoria.delete()
            resumo.categorias_removidas += 1


def _semear_produtos(
    unidade: Unidade,
    categoria: Categoria,
    descricao: dict[str, Any],
    resumo: ResumoSemeadura,
) -> None:
    vigentes, criados, atualizados = _aplicar(
        existentes=_produtos_por_nome(unidade, categoria, descricao),
        desejados={produto["nome"]: produto for produto in descricao["produtos"]},
        criar=lambda nome, dados: Produto.objetos.sem_escopo().create(
            unidade=unidade,
            categoria=categoria,
            **_campos_do_produto(dados),
        ),
        campos=_campos_do_produto,
    )
    resumo.produtos_criados += criados
    resumo.produtos_atualizados += atualizados

    for produto in descricao["produtos"]:
        _semear_grupos(unidade, vigentes[produto["nome"]], produto, resumo)


def _semear_grupos(
    unidade: Unidade,
    produto: Produto,
    descricao: dict[str, Any],
    resumo: ResumoSemeadura,
) -> None:
    grupos = descricao["grupos_adicionais"]
    existentes = _por_nome(
        GrupoAdicional.objetos.por_unidade(unidade).filter(produto=produto)
    )
    desejados = {grupo["nome"]: grupo for grupo in grupos}

    for nome, grupo in existentes.items():
        if nome not in desejados:
            grupo.delete()
            resumo.grupos_removidos += 1

    vigentes, criados, atualizados = _aplicar(
        existentes=existentes,
        desejados=desejados,
        criar=lambda nome, dados: GrupoAdicional.objetos.sem_escopo().create(
            unidade=unidade,
            produto=produto,
            nome=nome,
            **_campos_do_grupo(dados),
        ),
        campos=_campos_do_grupo,
    )
    resumo.grupos_criados += criados
    resumo.grupos_atualizados += atualizados

    for grupo in grupos:
        _semear_adicionais(unidade, vigentes[grupo["nome"]], grupo, resumo)


def _semear_adicionais(
    unidade: Unidade,
    grupo: GrupoAdicional,
    descricao: dict[str, Any],
    resumo: ResumoSemeadura,
) -> None:
    existentes = _por_nome(Adicional.objetos.por_unidade(unidade).filter(grupo=grupo))
    desejados = {adicional["nome"]: adicional for adicional in descricao["adicionais"]}

    for nome, adicional in existentes.items():
        if nome not in desejados:
            adicional.delete()
            resumo.adicionais_removidos += 1

    _, criados, atualizados = _aplicar(
        existentes=existentes,
        desejados=desejados,
        criar=lambda nome, dados: Adicional.objetos.sem_escopo().create(
            unidade=unidade,
            grupo=grupo,
            nome=nome,
            **_campos_do_adicional(dados),
        ),
        campos=_campos_do_adicional,
    )
    resumo.adicionais_criados += criados
    resumo.adicionais_atualizados += atualizados


def _campos_do_produto(dados: dict[str, Any]) -> dict[str, Any]:
    return {
        "nome": dados["nome"],
        "descricao": dados["descricao"],
        "preco": Decimal(dados["preco"]),
        "chave_foto": dados["chave_foto"],
        "ordem": dados["ordem"],
        "ativo": True,
        "disponivel": True,
        "venda_avulsa": dados.get("venda_avulsa", True),
        "informacoes": dados.get("informacoes", {}),
    }


def _produtos_por_nome(unidade, categoria, descricao):
    existentes = _por_nome(
        Produto.objetos.por_unidade(unidade).filter(categoria=categoria)
    )
    for produto in descricao["produtos"]:
        anterior, nome = produto.get("nome_anterior"), produto["nome"]
        if not anterior or anterior == nome or anterior not in existentes:
            continue
        if nome in existentes:
            raise ValueError(f"Correção de nome ambígua: {anterior!r} e {nome!r}.")
        existentes[nome] = existentes.pop(anterior)
    return existentes


def _campos_do_grupo(dados: dict[str, Any]) -> dict[str, Any]:
    return {
        "minimo_selecoes": dados["minimo_selecoes"],
        "maximo_selecoes": dados["maximo_selecoes"],
    }


def _campos_do_adicional(dados: dict[str, Any]) -> dict[str, Any]:
    return {
        "acrescimo_preco": Decimal(dados["acrescimo_preco"]),
        "disponivel": True,
    }


def _por_nome(registros: Iterable[Any]) -> dict[str, Any]:
    return {registro.nome: registro for registro in registros}


def _aplicar(
    *,
    existentes: dict[str, Any],
    desejados: dict[str, dict[str, Any]],
    criar: Callable[[str, dict[str, Any]], Any],
    campos: Callable[[dict[str, Any]], dict[str, Any]],
) -> tuple[dict[str, Any], int, int]:
    """Cria o que falta, atualiza o que mudou e conta cada operação."""
    vigentes: dict[str, Any] = {}
    criados = atualizados = 0

    for nome, dados in desejados.items():
        registro = existentes.get(nome)
        if registro is None:
            vigentes[nome] = criar(nome, dados)
            criados += 1
            continue
        if _atualizar(registro, campos(dados)):
            atualizados += 1
        vigentes[nome] = registro

    return vigentes, criados, atualizados


def _atualizar(registro: Any, campos: dict[str, Any]) -> bool:
    if isinstance(registro, Produto) and registro.foto_personalizada:
        campos.pop("chave_foto", None)
    alterados = [
        campo for campo, valor in campos.items() if getattr(registro, campo) != valor
    ]
    if not alterados:
        return False

    for campo in alterados:
        setattr(registro, campo, campos[campo])
    registro.save(update_fields=[*alterados, "atualizado_em"])
    return True
