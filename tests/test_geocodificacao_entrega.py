import io
import json
from urllib.parse import parse_qs, urlsplit
from urllib.request import OpenerDirector

import pytest

from pedidos.geocodificacao_entrega import coordenadas_de_entrega

pytestmark = pytest.mark.django_db

ENDERECO = {
    "cidade": "Belo Horizonte",
    "bairro": "Savassi",
    "cep": "30140-010",
    "numero": "450",
    "logradouro": "Praça da Liberdade",
    "complemento": "sala 77",
    "referencia": "contato privado",
}


@pytest.fixture
def amazon(monkeypatch, settings):
    settings.AMAZON_LOCATION_CHAVE = "chave-ficticia"
    consultas = []
    resultados = [
        {
            "PlaceType": "PointAddress",
            "Address": {
                "Country": {"Code2": "BR"},
                "Region": {"Code": "MG"},
                "Locality": "Belo Horizonte",
                "PostalCode": "30140010",
                "Street": "Praca Liberdade",
                "AddressNumber": "450",
            },
            "Position": [-43.93, -19.93],
        }
    ]

    def atender(self, requisicao, **opcoes):
        consultas.append(requisicao)
        return io.BytesIO(json.dumps({"ResultItems": resultados}).encode())

    monkeypatch.setattr(OpenerDirector, "open", atender)
    return resultados, consultas


def test_consulta_somente_dados_postais_e_devolve_latitude_primeiro(amazon):
    _, consultas = amazon
    assert coordenadas_de_entrega(ENDERECO) == (-19.93, -43.93, "MG")
    (consulta,) = consultas
    destino = urlsplit(consulta.full_url)
    assert destino.scheme == "https"
    assert destino.netloc == "places.geo.sa-east-1.amazonaws.com"
    assert destino.path == "/v2/geocode"
    assert parse_qs(destino.query) == {"key": ["chave-ficticia"]}
    assert consulta.get_method() == "POST"
    corpo = json.loads(consulta.data)
    assert corpo["IntendedUse"] == "SingleUse"
    assert corpo["QueryComponents"] == {
        "Country": "BRA",
        "Locality": "Belo Horizonte",
        "Street": "Praça da Liberdade",
        "AddressNumber": "450",
        "PostalCode": "30140-010",
    }
    assert b"sala 77" not in consulta.data
    assert b"contato privado" not in consulta.data


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("Street", "Rua Liberdade"),
        ("AddressNumber", "45"),
        ("Locality", "Contagem"),
        ("PostalCode", "30140-000"),
        ("Country", {"Code2": "US"}),
        ("Region", {"Code": "ZZ"}),
    ],
)
def test_recusa_dados_postais_divergentes(amazon, campo, valor):
    resultados, _ = amazon
    resultados[0]["Address"][campo] = valor
    with pytest.raises(ValueError, match="localização"):
        coordenadas_de_entrega(ENDERECO)


@pytest.mark.parametrize("caso", ["rua", "vazio", "ambiguo", "invalido", "invertido"])
def test_nao_despacha_para_local_inseguro(amazon, caso):
    resultados, _ = amazon
    if caso == "rua":
        resultados[0]["PlaceType"] = "Street"
    elif caso == "vazio":
        resultados.clear()
    elif caso == "ambiguo":
        resultados.append(resultados[0])
    elif caso == "invalido":
        resultados[0]["Position"] = [float("nan"), 0]
    else:
        resultados[0]["Position"] = [-19.93, -43.93]
    with pytest.raises(ValueError, match="localização"):
        coordenadas_de_entrega(ENDERECO)


@pytest.mark.parametrize(
    ("abreviado", "completo"),
    [
        ("Av. do Contorno", "Avenida do Contorno"),
        ("R. Paraíba", "Rua Paraiba"),
        ("Pça. da Liberdade", "Praça Liberdade"),
    ],
)
def test_aceita_abreviacao_do_tipo_de_logradouro(amazon, abreviado, completo):
    resultados, _ = amazon
    resultados[0]["Address"]["Street"] = completo
    assert coordenadas_de_entrega({**ENDERECO, "logradouro": abreviado}) == (
        -19.93,
        -43.93,
        "MG",
    )


@pytest.mark.parametrize("outra_opcao", ["aproximada", "cep_divergente"])
def test_aceita_logradouro_sem_prefixo_quando_ha_um_unico_endereco_exato(
    amazon, outra_opcao
):
    resultados, _ = amazon
    resultados[0]["Address"]["Street"] = "Rua dos Ipês"
    alternativa = {**resultados[0], "Position": [-43.92, -19.92]}
    if outra_opcao == "aproximada":
        alternativa["PlaceType"] = "InterpolatedAddress"
    else:
        alternativa["Address"] = {**alternativa["Address"], "PostalCode": "00000000"}
    resultados.insert(0, alternativa)
    assert coordenadas_de_entrega({**ENDERECO, "logradouro": "Ipês"}) == (
        -19.93,
        -43.93,
        "MG",
    )


def test_recusa_dois_enderecos_exatos_para_logradouro_sem_prefixo(amazon):
    resultados, _ = amazon
    resultados[0]["Address"]["Street"] = "Rua dos Ipês"
    resultados.append(
        {
            **resultados[0],
            "Address": {**resultados[0]["Address"], "Street": "Travessa dos Ipês"},
            "Position": [-43.92, -19.92],
        },
    )
    with pytest.raises(ValueError, match="localização"):
        coordenadas_de_entrega({**ENDERECO, "logradouro": "Ipês"})


def test_apos_300_consultas_so_volta_a_consultar_no_dia_seguinte(amazon, monkeypatch):
    from datetime import date

    from django.utils import timezone

    _, consultas = amazon
    monkeypatch.setattr(timezone, "localdate", lambda: date(2026, 12, 14))
    for _ in range(300):
        coordenadas_de_entrega(ENDERECO)
    with pytest.raises(ValueError, match="limite diário"):
        coordenadas_de_entrega(ENDERECO)
    assert len(consultas) == 300
    monkeypatch.setattr(timezone, "localdate", lambda: date(2026, 12, 15))
    coordenadas_de_entrega(ENDERECO)
    assert len(consultas) == 301


def test_erro_de_rede_nao_revela_a_chave(amazon, monkeypatch):
    def falhar(self, requisicao, **opcoes):
        raise OSError(requisicao.full_url)

    monkeypatch.setattr(OpenerDirector, "open", falhar)
    with pytest.raises(ValueError, match="indisponível") as erro:
        coordenadas_de_entrega(ENDERECO)
    assert "chave-ficticia" not in str(erro.value)
