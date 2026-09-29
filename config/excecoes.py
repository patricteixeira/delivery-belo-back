from rest_framework.exceptions import (
    APIException,
    NotAuthenticated,
    ParseError,
    PermissionDenied,
    Throttled,
    ValidationError,
)
from rest_framework.views import exception_handler


class CredenciaisInvalidasApi(APIException):
    status_code = 401
    default_detail = "Credenciais inválidas."
    default_code = "credenciais_invalidas"


class TransicaoPedidoInvalidaApi(APIException):
    status_code = 409
    default_detail = "Transição de estado não permitida."
    default_code = "transicao_invalida"


class RecursoEmUsoApi(APIException):
    status_code = 409
    default_detail = "O recurso está em uso e não pode ser removido."
    default_code = "recurso_em_uso"


class ConflitoImpressao(APIException):
    status_code = 409
    default_code = "impressao_indisponivel"


def tratar_excecao_api(excecao, contexto):
    resposta = exception_handler(excecao, contexto)
    if resposta is None:
        return None

    if isinstance(excecao, ValidationError):
        resposta.data = {
            "erro": {
                "codigo": "VALIDACAO",
                "mensagem": "Dados inválidos.",
                "campos": _normalizar_detalhes(excecao.detail),
            }
        }
        return resposta

    if isinstance(excecao, ParseError):
        resposta.data = {
            "erro": {
                "codigo": "VALIDACAO",
                "mensagem": "Dados inválidos.",
            }
        }
        return resposta

    codigo, mensagem = _traduzir_excecao(excecao, resposta.status_code)
    resposta.data = {"erro": {"codigo": codigo, "mensagem": mensagem}}
    return resposta


def _traduzir_excecao(excecao, status_http: int) -> tuple[str, str]:
    if isinstance(excecao, CredenciaisInvalidasApi):
        return "CREDENCIAIS_INVALIDAS", "Credenciais inválidas."
    if isinstance(excecao, TransicaoPedidoInvalidaApi):
        return "TRANSICAO_INVALIDA", "Transição de estado não permitida."
    if isinstance(excecao, RecursoEmUsoApi):
        return "RECURSO_EM_USO", "O recurso está em uso e não pode ser removido."
    if isinstance(excecao, ConflitoImpressao):
        return "IMPRESSAO_INDISPONIVEL", str(excecao.detail)
    if isinstance(excecao, NotAuthenticated):
        return "NAO_AUTENTICADO", "Autenticação necessária."
    if isinstance(excecao, Throttled):
        return "LIMITE_EXCEDIDO", "Limite de tentativas excedido."
    if isinstance(excecao, PermissionDenied) and str(excecao.detail).startswith(
        "CSRF Failed"
    ):
        return "CSRF_INVALIDO", "Token CSRF ausente ou inválido."
    if isinstance(excecao, PermissionDenied):
        return "SEM_PERMISSAO", "Permissão insuficiente."
    if status_http == 404:
        return "NAO_ENCONTRADO", "Recurso não encontrado."
    return "ERRO_API", "Não foi possível processar a solicitação."


def _normalizar_detalhes(detalhes):
    if isinstance(detalhes, dict):
        return {
            str(campo): _normalizar_detalhes(valor) for campo, valor in detalhes.items()
        }
    if isinstance(detalhes, list):
        return [_normalizar_detalhes(valor) for valor in detalhes]
    return str(detalhes)
