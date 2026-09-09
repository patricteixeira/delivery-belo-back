from typing import Any

from django.core.management.base import BaseCommand, CommandError

from cardapio.semeadura import (
    UnidadeDoCardapioNaoEncontrada,
    ler_cardapio_do_belo_cafe,
    semear_cardapio,
)


class Command(BaseCommand):
    """Traduz a linha de comando para `cardapio.semeadura`, sem decidir nada."""

    help = (
        "Aplica às unidades o cardápio publicado das casas do Belô Café. "
        "O que saiu do cardápio é removido; pedidos antigos guardam o snapshot."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--unidade",
            dest="slug_unidade",
            default="",
            help="Semeia apenas a unidade com este slug (ex.: bh).",
        )
        parser.add_argument(
            "--simular",
            action="store_true",
            help="Mostra o que mudaria sem gravar nada.",
        )

    def handle(self, *args: Any, **opcoes: Any) -> None:
        cardapio = self._selecionar(
            ler_cardapio_do_belo_cafe(),
            opcoes["slug_unidade"],
        )

        try:
            resumos = semear_cardapio(cardapio, apenas_simular=opcoes["simular"])
        except UnidadeDoCardapioNaoEncontrada as erro:
            raise CommandError(str(erro)) from erro

        for resumo in resumos:
            self.stdout.write(resumo.descrever())

        if opcoes["simular"]:
            self.stdout.write(self.style.WARNING("Simulação: nada foi gravado."))
        else:
            self.stdout.write(self.style.SUCCESS("Cardápio semeado."))

    def _selecionar(self, cardapio: dict[str, Any], slug: str) -> dict[str, Any]:
        if not slug:
            return cardapio

        escolhidas = [
            unidade for unidade in cardapio["unidades"] if unidade["slug"] == slug
        ]
        if not escolhidas:
            disponiveis = ", ".join(unidade["slug"] for unidade in cardapio["unidades"])
            raise CommandError(
                f"O cardápio não descreve a unidade {slug!r}. "
                f"Disponíveis: {disponiveis}."
            )
        return {**cardapio, "unidades": escolhidas}
