import json
import re
import unicodedata
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from django.conf import settings
from django.db.models import F
from django.utils import timezone

from .models import ConsultasGeocodificacao
from .rotas_entrega import SemRedirecionamento

URL_GEOCODIFICACAO = "https://places.geo.sa-east-1.amazonaws.com/v2/geocode"
LIMITE_DIARIO = 300
TIPOS_LOGRADOURO = {"av": "avenida", "r": "rua", "pca": "praca"}
ESTADOS = frozenset(
    [
        "AC",
        "AL",
        "AP",
        "AM",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MT",
        "MS",
        "MG",
        "PA",
        "PB",
        "PR",
        "PE",
        "PI",
        "RJ",
        "RN",
        "RS",
        "RO",
        "RR",
        "SC",
        "SP",
        "SE",
        "TO",
    ]
)


def _reservar_consulta():
    hoje = timezone.localdate()
    ConsultasGeocodificacao.objects.get_or_create(data=hoje)
    # A condição e o incremento ocorrem no mesmo UPDATE, inclusive entre workers.
    reservada = ConsultasGeocodificacao.objects.filter(
        data=hoje, quantidade__lt=LIMITE_DIARIO
    ).update(quantidade=F("quantidade") + 1)
    if not reservada:
        raise ValueError("Atingimos o limite diário de consultas. Confira a entrega.")


def _normalizar(texto):
    decomposicao = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(letra for letra in decomposicao if not unicodedata.combining(letra))


def _logradouro(texto):
    # A AWS pode devolver "Praça Liberdade" para "Praça da Liberdade".
    termos = re.findall(r"\w+", _normalizar(texto))
    if not termos:
        raise ValueError
    termos[0] = TIPOS_LOGRADOURO.get(termos[0], termos[0])
    return [termo for termo in termos if termo not in {"da", "das", "de", "do", "dos"}]


def _consultar(endereco):
    if not settings.AMAZON_LOCATION_CHAVE:
        raise ValueError("O serviço de localização está indisponível.")
    parametros = urlencode({"key": settings.AMAZON_LOCATION_CHAVE})
    corpo = {
        "QueryComponents": {
            "Country": "BRA",
            "Locality": endereco["cidade"],
            "Street": endereco["logradouro"],
            "AddressNumber": endereco["numero"],
            "PostalCode": endereco["cep"],
        },
        "Language": "pt-BR",
        "MaxResults": 2,
        "IntendedUse": "SingleUse",
    }
    requisicao = Request(
        f"{URL_GEOCODIFICACAO}?{parametros}",
        data=json.dumps(corpo).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    _reservar_consulta()
    try:
        with build_opener(SemRedirecionamento()).open(
            requisicao, timeout=5
        ) as resposta:
            return json.loads(resposta.read(65536))
    except (OSError, ValueError):
        raise ValueError("O serviço de localização está indisponível.") from None


def _conferir_endereco(encontrado, endereco):
    return (
        encontrado["Country"]["Code2"] == "BR"
        and encontrado["Region"]["Code"] in ESTADOS
        and _normalizar(encontrado["Locality"]) == _normalizar(endereco["cidade"])
        and _logradouro(encontrado["Street"]) == _logradouro(endereco["logradouro"])
        and encontrado["AddressNumber"] == endereco["numero"]
        and encontrado["PostalCode"].replace("-", "")
        == endereco["cep"].replace("-", "")
    )


def coordenadas_de_entrega(endereco):
    dados = _consultar(endereco)
    try:
        (resultado,) = dados["ResultItems"]
        encontrado = resultado["Address"]
        longitude, latitude = resultado["Position"]
        if (
            resultado["PlaceType"] != "PointAddress"
            or not _conferir_endereco(encontrado, endereco)
            or not -74 <= longitude <= -34
            or not -34 <= latitude <= 6
        ):
            raise ValueError
        return latitude, longitude, encontrado["Region"]["Code"]
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ValueError(
            "Não foi possível confirmar a localização exata do endereço."
        ) from None
