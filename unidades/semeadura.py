"""Correção do perfil público das casas a partir de um arquivo de dados versionado.

`dados/casas_belo_cafe.json` guarda nome e endereço como estão publicados e o número
do bot de pedidos de cada casa. Expediente não entra aqui: ele é operação da casa e
vive no painel (D-019).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.db import transaction

from .models import Unidade
from .servicos import alterar_perfil_publico

CAMINHO_CASAS_BELO_CAFE = (
    Path(__file__).resolve().parent / "dados" / "casas_belo_cafe.json"
)


class CasaSemUnidade(LookupError):
    pass


class _SimulacaoConcluida(Exception):
    """Interrompe a transação da simulação para que nada seja gravado."""


@dataclass
class ResumoCasa:
    slug: str
    nome_alterado: bool = False
    endereco_alterado: bool = False
    whatsapp_alterado: bool = False

    def descrever(self) -> str:
        mudancas = [
            rotulo
            for rotulo, mudou in (
                ("nome", self.nome_alterado),
                ("endereço", self.endereco_alterado),
                ("WhatsApp", self.whatsapp_alterado),
            )
            if mudou
        ]
        return f"{self.slug}: {', '.join(mudancas) if mudancas else 'nada a corrigir'}"


def ler_casas_do_belo_cafe(caminho: Path | None = None) -> dict[str, Any]:
    """Lê o perfil público copiado das casas, sem tocar no banco."""
    with open(caminho or CAMINHO_CASAS_BELO_CAFE, encoding="utf-8") as arquivo:
        return json.load(arquivo)


def semear_casas(
    casas: dict[str, Any],
    *,
    apenas_simular: bool = False,
) -> list[ResumoCasa]:
    """Deixa nome e endereço de cada unidade iguais aos descritos em `casas`."""
    resumos: list[ResumoCasa] = []
    try:
        with transaction.atomic():
            for descricao in casas["casas"]:
                resumos.append(_semear_casa(descricao))
            if apenas_simular:
                raise _SimulacaoConcluida
    except _SimulacaoConcluida:
        pass
    return resumos


def _semear_casa(descricao: dict[str, Any]) -> ResumoCasa:
    unidade = _obter_unidade(descricao["slug"])
    resumo = ResumoCasa(slug=unidade.slug)

    if unidade.nome != descricao["nome"]:
        unidade.nome = descricao["nome"]
        unidade.save(update_fields=("nome", "atualizado_em"))
        resumo.nome_alterado = True

    endereco_anterior = unidade.endereco
    if endereco_anterior != descricao["endereco"]:
        # A validação profunda do endereço é de `servicos.py`; aqui só se traduz o
        # arquivo. O endereço já gravado passou por lá, então igualdade exata basta
        # para saber que não há o que regravar.
        alterar_perfil_publico(
            unidade=unidade,
            alteracoes={"endereco": descricao["endereco"]},
        )
        resumo.endereco_alterado = unidade.endereco != endereco_anterior

    numero_whatsapp = descricao.get("numero_whatsapp", "")
    if unidade.numero_whatsapp != numero_whatsapp:
        unidade.numero_whatsapp = numero_whatsapp
        unidade.save(update_fields=("numero_whatsapp", "atualizado_em"))
        resumo.whatsapp_alterado = True

    return resumo


def _obter_unidade(slug: str) -> Unidade:
    try:
        return Unidade.objects.get(slug=slug)
    except Unidade.DoesNotExist as erro:
        raise CasaSemUnidade(
            f"Nenhuma unidade com o slug {slug!r}. Crie a unidade antes de corrigir."
        ) from erro
