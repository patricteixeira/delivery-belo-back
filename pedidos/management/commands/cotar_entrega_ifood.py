from os import getenv
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from pedidos.ifood_sob_demanda import EntregaIfoodIndisponivel, SobDemandaIfood


class Command(BaseCommand):
    help = "Consulta preço e cobertura do iFood Sob Demanda sem chamar entregador."

    def add_arguments(self, parser):
        parser.add_argument("latitude", type=float)
        parser.add_argument("longitude", type=float)

    def handle(self, *args, **opcoes):
        loja = getenv("IFOOD_LOJA_ID")
        aplicativo = getenv("IFOOD_APLICATIVO_ID")
        segredo = getenv("IFOOD_APLICATIVO_SEGREDO")
        if not (loja and aplicativo and segredo):
            raise CommandError(
                "Credenciais do iFood ausentes. Configure IFOOD_LOJA_ID, "
                "IFOOD_APLICATIVO_ID e IFOOD_APLICATIVO_SEGREDO no ambiente."
            )

        try:
            cliente = SobDemandaIfood(UUID(loja), aplicativo, segredo)
        except ValueError:
            raise CommandError(
                "Informe um identificador de loja iFood válido."
            ) from None
        try:
            cotacao = cliente.cotar(
                latitude=opcoes["latitude"], longitude=opcoes["longitude"]
            )
        except (EntregaIfoodIndisponivel, ValueError) as erro:
            raise CommandError(str(erro)) from None
        self.stdout.write(
            f"Preço cotado pelo iFood R$ {cotacao.valor:.2f} • "
            f"{cotacao.distancia_metros} m • "
            f"até {cotacao.prazo_maximo_segundos // 60} min"
        )
