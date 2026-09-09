from typing import Any

from django.core.management.base import BaseCommand, CommandError

from unidades.semeadura import CasaSemUnidade, ler_casas_do_belo_cafe, semear_casas
from unidades.servicos import PerfilPublicoInvalido


class Command(BaseCommand):
    """Traduz a linha de comando para `unidades.semeadura`, sem decidir nada."""

    help = (
        "Corrige nome e endereço das unidades com o perfil público das casas do "
        "Belô Café. Não toca no expediente."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--simular",
            action="store_true",
            help="Mostra o que mudaria sem gravar nada.",
        )

    def handle(self, *args: Any, **opcoes: Any) -> None:
        try:
            resumos = semear_casas(
                ler_casas_do_belo_cafe(),
                apenas_simular=opcoes["simular"],
            )
        except (CasaSemUnidade, PerfilPublicoInvalido) as erro:
            raise CommandError(str(erro)) from erro

        for resumo in resumos:
            self.stdout.write(resumo.descrever())

        if opcoes["simular"]:
            self.stdout.write(self.style.WARNING("Simulação: nada foi gravado."))
        else:
            self.stdout.write(self.style.SUCCESS("Casas corrigidas."))
