import json
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings

URL_ROTAS = "https://routes.googleapis.com/directions/v2:computeRoutes"
CAMPOS_ENDERECO_ROTA = ("logradouro", "numero", "bairro", "cidade", "cep")
TIPOS_COM_NUMERO = frozenset({"street_address", "premise", "subpremise"})


class ServicoDeRotasIndisponivel(OSError):
    pass


class TrajetoNaoEncontrado(ValueError):
    pass


class SemRedirecionamento(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _endereco_completo(endereco):
    campos = [endereco.get(campo, "") for campo in CAMPOS_ENDERECO_ROTA]
    if any(not isinstance(valor, str) or not valor.strip() for valor in campos):
        raise TrajetoNaoEncontrado(
            "Informe um endereço completo para calcular o trajeto."
        )
    return ", ".join([*campos, "Brasil"])


def _local_preciso(local):
    return (
        local.get("geocoderStatus", {}).get("code", 0) == 0
        and not local.get("partialMatch", False)
        and bool(TIPOS_COM_NUMERO.intersection(local.get("type", [])))
    )


def distancia_por_trajeto(origem, destino):
    chave = settings.GOOGLE_ROUTES_CHAVE
    if not chave or not origem:
        raise ServicoDeRotasIndisponivel(
            "O serviço de cálculo de trajetos não está configurado."
        )
    corpo = {
        "origin": {"address": _endereco_completo(origem)},
        "destination": {"address": _endereco_completo(destino)},
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_UNAWARE",
        "regionCode": "br",
    }
    requisicao = Request(
        URL_ROTAS,
        data=json.dumps(corpo).encode(),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": chave,
            "X-Goog-FieldMask": (
                "routes.distanceMeters,geocodingResults.origin,"
                "geocodingResults.destination"
            ),
        },
    )
    try:
        with build_opener(SemRedirecionamento()).open(
            requisicao, timeout=5
        ) as resposta:
            documento = json.loads(resposta.read(64 * 1024))
    except HTTPError as erro:
        if erro.code == 400:
            raise TrajetoNaoEncontrado(
                "Não foi possível localizar o endereço informado."
            ) from None
        raise ServicoDeRotasIndisponivel(
            "Não foi possível calcular o trajeto agora."
        ) from None
    except (URLError, OSError, ValueError):
        raise ServicoDeRotasIndisponivel(
            "Não foi possível calcular o trajeto agora."
        ) from None

    try:
        locais = documento.get("geocodingResults", {})
        if not _local_preciso(locais.get("origin", {})) or not _local_preciso(
            locais.get("destination", {})
        ):
            raise TrajetoNaoEncontrado(
                "Confira o número, a rua e o CEP do endereço de entrega."
            )
        rotas = documento.get("routes", [])
        if not rotas:
            raise TrajetoNaoEncontrado("Não há trajeto de entrega para este endereço.")
        distancia = rotas[0]["distanceMeters"]
        if type(distancia) is not int or distancia < 0:
            raise ValueError
    except TrajetoNaoEncontrado:
        raise
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ServicoDeRotasIndisponivel(
            "O serviço de trajetos retornou dados inválidos."
        ) from None
    return distancia
