import json
import logging
import random
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import wraps
from hmac import compare_digest
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener
from uuid import UUID

from pedidos.rotas_entrega import SemRedirecionamento

URL_API_IFOOD = "https://merchant-api.ifood.com.br"
registro = logging.getLogger(__name__)


def link_rastreio_valido(link):
    if (
        not isinstance(link, str)
        or len(link) > 500
        or not link.isprintable()
        or "\\" in link
        or any(caractere.isspace() for caractere in link)
    ):
        return False
    try:
        partes = urlsplit(link)
    except ValueError:
        return False
    return partes.scheme == "https" and partes.netloc == "meupedido.ifood.com.br"


class EntregaIfoodIndisponivel(Exception):
    pass


class SolicitacaoIfoodSemConfirmacao(Exception):
    """O iFood pode ter recebido a solicitação. Confirme antes de refazer."""


@dataclass(frozen=True)
class EntregaSolicitadaIfood:
    identificador: UUID
    link_rastreio: str


@dataclass(frozen=True)
class CotacaoIfood:
    identificador: UUID
    expira_em: datetime
    valor: Decimal
    distancia_metros: int
    prazo_maximo_segundos: int


def _ler_cotacao(dados):
    return CotacaoIfood(
        identificador=UUID(dados["id"]),
        expira_em=datetime.fromisoformat(dados["expirationAt"]),
        valor=Decimal(dados["quote"]["netValue"]),
        distancia_metros=dados["distance"],
        prazo_maximo_segundos=dados["deliveryTime"]["max"],
    )


def _enviar(requisicao):
    with build_opener(SemRedirecionamento()).open(requisicao, timeout=5) as resposta:
        conteudo = resposta.read(512 * 1024)
        return json.loads(conteudo, parse_float=Decimal) if conteudo else None


def _consultar(requisicao):
    """Repete leituras e obtenção de token, nunca o despacho de corrida."""
    for tentativa in range(3):
        try:
            return _enviar(requisicao)
        except OSError as erro:
            status = getattr(erro, "code", 0)
            if tentativa == 2 or (status and status < 500 and status != 429):
                raise
            espera = 2**tentativa + random.uniform(0, 0.3)
            if isinstance(erro, HTTPError):
                atraso = erro.headers.get("Retry-After") if erro.headers else None
                if atraso:
                    if not atraso.isdigit() or int(atraso) > 4:
                        raise
                    espera = max(espera, int(atraso))
                erro.close()
            registro.warning(
                "Consulta iFood falhou status=%s tentativa=%s", status, tentativa + 1
            )
            time.sleep(espera)


def _erro_cotacao(erro):
    if erro.code == 403:
        return "Confira a autorização do módulo de entregas para esta loja no iFood."
    if erro.code == 400:
        try:
            codigo = json.loads(erro.read(8192))["error"]["code"]
        except (OSError, ValueError, KeyError, TypeError):
            codigo = None
        if codigo in ("UnavailableFleet", "HighDemand", "NRELimitExceeded"):
            return "O iFood está sem entregadores disponíveis para este endereço."
        if codigo in ("ServiceAreaMismatch", "DeliveryDistanceTooHigh"):
            return "O iFood não atende este endereço de entrega."
        if codigo == "MerchantEasyDeliveryDisabled":
            return "O Sob Demanda ainda não está liberado para esta loja no iFood."
        if codigo == "OffOpeningHours":
            return "O iFood está fora do horário de entregas para esta loja."
    return "Não foi possível consultar a entrega no iFood agora."


def _medir(operacao):
    """Registra apenas o nome da operação, o resultado e a latência."""

    @wraps(operacao)
    def executar(*args, **kwargs):
        inicio = time.monotonic()
        resultado = "falha"
        try:
            retorno = operacao(*args, **kwargs)
            resultado = "sucesso"
            return retorno
        except SolicitacaoIfoodSemConfirmacao:
            resultado = "incerto"
            raise
        finally:
            duracao = round((time.monotonic() - inicio) * 1000)
            nivel = logging.INFO if resultado == "sucesso" else logging.WARNING
            if duracao > 30_000:
                nivel = logging.ERROR
            registro.log(
                nivel,
                "ifood operacao=%s resultado=%s duracao_ms=%d",
                operacao.__name__,
                resultado,
                duracao,
            )

    return executar


class SobDemandaIfood:
    def __init__(
        self, loja: UUID, identificador_aplicativo: str, segredo_aplicativo: str
    ):
        self.loja = loja
        self.identificador_aplicativo = identificador_aplicativo
        self.segredo_aplicativo = segredo_aplicativo
        self._token = ""
        self._renovar_em = 0.0

    def _autenticar(self):
        if self._token and time.monotonic() < self._renovar_em:
            return self._token
        dados = urlencode(
            {
                "grantType": "client_credentials",
                "clientId": self.identificador_aplicativo,
                "clientSecret": self.segredo_aplicativo,
            }
        )
        requisicao = Request(
            f"{URL_API_IFOOD}/authentication/v1.0/oauth/token",
            data=dados.encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            resposta = _consultar(requisicao)
            token = resposta["accessToken"]
            validade = int(resposta.get("expiresIn", 0))
            if not isinstance(token, str) or not token:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            registro.error("Falha na renovação de acesso ao iFood")
            raise EntregaIfoodIndisponivel(
                "Não foi possível autenticar a aplicação no iFood."
            ) from None
        self._token = token
        self._renovar_em = time.monotonic() + max(0, validade - 300)
        return token

    def _operar(self, caminho, *, corpo=None, chave=None, escrita=False):
        cabecalhos = {
            "Authorization": f"Bearer {self._autenticar()}",
            "Content-Type": "application/json",
        }
        if chave:
            cabecalhos["Idempotency-Key"] = str(chave)
        requisicao = Request(
            URL_API_IFOOD + caminho,
            method="POST" if escrita else "GET",
            data=json.dumps(corpo).encode() if corpo is not None else None,
            headers=cabecalhos,
        )
        try:
            return _enviar(requisicao) if escrita else _consultar(requisicao)
        except (ValueError, OSError) as erro:
            if isinstance(erro, HTTPError):
                erro.close()
                if erro.code == 401:
                    self._renovar_em = 0
                if 400 <= erro.code < 500 and erro.code != 408:
                    raise EntregaIfoodIndisponivel(
                        "O iFood recusou a solicitação."
                    ) from None
            if escrita:
                raise SolicitacaoIfoodSemConfirmacao(
                    "Verifique a operação no iFood."
                ) from None
            raise EntregaIfoodIndisponivel("Consulta ao iFood indisponível.") from None

    @_medir
    def motivos_cancelamento(self, pedido):
        dados = self._operar(f"/shipping/v1.0/orders/{pedido}/cancellationReasons")
        if dados is None:
            return []
        try:
            return [
                {"codigo": int(item["cancelCodeId"]), "descricao": item["description"]}
                for item in dados
                if isinstance(item["description"], str) and item["description"].strip()
            ]
        except (ValueError, TypeError, KeyError):
            raise EntregaIfoodIndisponivel("Lista de motivos inválida.") from None

    @_medir
    def cancelar(self, pedido, motivo, chave):
        self._operar(
            f"/shipping/v1.0/orders/{pedido}/cancel",
            corpo={
                "reason": motivo["descricao"],
                "cancellationCode": str(motivo["codigo"]),
            },
            chave=chave,
            escrita=True,
        )

    @_medir
    def responder_endereco(self, pedido, aceitar, chave):
        verbo = "accept" if aceitar else "deny"
        self._operar(
            f"/shipping/v1.0/orders/{pedido}/{verbo}DeliveryAddressChange",
            chave=chave,
            escrita=True,
        )

    def _codigo_do_pedido(self, pedido):
        dados = self._operar(f"/order/v1.0/orders/{pedido}")
        try:
            entrega = dados["delivery"]
            if (
                dados["id"] != str(pedido)
                or dados["merchant"]["id"] != str(self.loja)
                or entrega["deliveredBy"] != "IFOOD"
            ):
                raise EntregaIfoodIndisponivel
            esperado = entrega.get("pickupCode")
        except (KeyError, TypeError):
            raise EntregaIfoodIndisponivel from None
        if esperado is not None and not (
            isinstance(esperado, str)
            and esperado.isascii()
            and esperado.isdecimal()
            and 4 <= len(esperado) <= 8
        ):
            raise EntregaIfoodIndisponivel
        return esperado

    @_medir
    def exige_codigo_coleta(self, pedido):
        return self._codigo_do_pedido(pedido) is not None

    @_medir
    def validar_coleta(self, pedido, codigo):
        """No Sob Demanda POS, a conferência não registra a retirada no iFood."""
        esperado = self._codigo_do_pedido(pedido)
        if esperado is None:
            raise EntregaIfoodIndisponivel
        return compare_digest(esperado, codigo)

    def _verificar_pedido_teste(self, pedido):
        if not isinstance(pedido, UUID):
            raise EntregaIfoodIndisponivel
        dados = self._operar(f"/order/v1.0/orders/{pedido}")
        try:
            if (
                dados["isTest"] is not True
                or dados["merchant"]["id"] != str(self.loja)
                or dados["id"] != str(pedido)
                or dados["salesChannel"] != "IFOOD"
                or dados["orderType"] != "DELIVERY"
                or dados["orderTiming"] != "IMMEDIATE"
                or dados["delivery"]["deliveredBy"] != "MERCHANT"
            ):
                raise EntregaIfoodIndisponivel("Pedido fora do cenário de teste.")
        except (KeyError, TypeError):
            raise EntregaIfoodIndisponivel("Dados incompletos do pedido.") from None

    @_medir
    def cotar_pedido_teste(self, pedido: UUID) -> CotacaoIfood:
        """Cenário 2 do Shipping, exclusivo de pedidos de teste da plataforma."""
        self._verificar_pedido_teste(pedido)
        dados = self._operar(f"/shipping/v1.0/orders/{pedido}/deliveryAvailabilities")
        try:
            return _ler_cotacao(dados)
        except (ValueError, ArithmeticError, TypeError, KeyError, AttributeError):
            raise EntregaIfoodIndisponivel("Cotação inválida.") from None

    @_medir
    def solicitar_entregador_teste(self, pedido: UUID, cotacao: CotacaoIfood):
        self._verificar_pedido_teste(pedido)
        if not cotacao.expira_em.tzinfo or cotacao.expira_em <= datetime.now(UTC):
            raise EntregaIfoodIndisponivel("Cotação expirada.")
        self._operar(
            f"/shipping/v1.0/orders/{pedido}/requestDriver",
            corpo={"quoteId": str(cotacao.identificador)},
            chave=str(cotacao.identificador),
            escrita=True,
        )

    @_medir
    def cotar(self, *, latitude: float, longitude: float) -> CotacaoIfood:
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            raise ValueError("Informe coordenadas válidas para o endereço de entrega.")
        token = self._autenticar()
        parametros = urlencode({"latitude": latitude, "longitude": longitude})
        base = f"{URL_API_IFOOD}/shipping/v1.0/merchants/{self.loja}"
        requisicao = Request(
            f"{base}/deliveryAvailabilities?{parametros}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        try:
            dados = _consultar(requisicao)
            return _ler_cotacao(dados)
        except HTTPError as erro:
            with erro:
                if erro.code == 401:
                    self._renovar_em = 0
                raise EntregaIfoodIndisponivel(_erro_cotacao(erro)) from None
        except (OSError, ArithmeticError, ValueError, KeyError, TypeError):
            raise EntregaIfoodIndisponivel(
                "Não foi possível consultar a entrega no iFood agora."
            ) from None

    @_medir
    def solicitar_entrega(self, pedido: dict) -> EntregaSolicitadaIfood:
        token = self._autenticar()
        requisicao = Request(
            f"{URL_API_IFOOD}/shipping/v1.0/merchants/{self.loja}/orders",
            data=json.dumps(pedido, allow_nan=False).encode(),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
        try:
            dados = _enviar(requisicao)
            link = dados["trackingUrl"]
            if not link_rastreio_valido(link):
                raise ValueError
            return EntregaSolicitadaIfood(UUID(dados["id"]), link)
        except HTTPError as erro:
            with erro:
                if erro.code == 401:
                    self._renovar_em = 0
                if erro.code in (400, 401, 403, 404, 422, 429):
                    raise EntregaIfoodIndisponivel(_erro_cotacao(erro)) from None
            raise SolicitacaoIfoodSemConfirmacao(
                "Confira no iFood se a entrega foi registrada antes de solicitar outra."
            ) from None
        except (OSError, ValueError, KeyError, TypeError):
            raise SolicitacaoIfoodSemConfirmacao(
                "Confira no iFood se a entrega foi registrada antes de solicitar outra."
            ) from None

    @_medir
    def consultar_eventos(self):
        # Só leituras podem ser repetidas. A criação de uma corrida é independente.
        for tentativa in range(2):
            try:
                return self._ler_eventos()
            except (OSError, ValueError) as erro:
                if getattr(erro, "code", None) == 401:
                    self._renovar_em = 0
                    if not tentativa:
                        continue
                raise EntregaIfoodIndisponivel(
                    "Não foi possível consultar os eventos de entrega do iFood."
                ) from None

    def _ler_eventos(self):
        token = self._autenticar()
        endereco = f"{URL_API_IFOOD}/events/v1.0/events:polling?excludeHeartbeat=true"
        requisicao = Request(
            endereco,
            headers={
                "Authorization": f"Bearer {token}",
                "x-polling-merchants": str(self.loja),
                "Accept": "application/json",
            },
        )
        eventos = _consultar(requisicao)
        if eventos is not None and not isinstance(eventos, list):
            raise ValueError
        return eventos or []

    @_medir
    def confirmar_eventos(self, identificadores):
        token = self._autenticar()
        requisicao = Request(
            f"{URL_API_IFOOD}/events/v1.0/events/acknowledgment",
            data=json.dumps([{"id": valor} for valor in identificadores]).encode(),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
        try:
            _enviar(requisicao)
        except (OSError, ValueError) as erro:
            if isinstance(erro, HTTPError):
                erro.close()
                if erro.code == 401:
                    self._renovar_em = 0
            raise EntregaIfoodIndisponivel(
                "Não foi possível confirmar o recebimento dos eventos do iFood."
            ) from None
