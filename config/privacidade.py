import logging

from django.utils.cache import add_never_cache_headers


def proteger_respostas(obter_resposta):
    def aplicar(requisicao):
        resposta = obter_resposta(requisicao)
        caminho = requisicao.path_info
        if not caminho.startswith(("/api/", "/admin/")):
            return resposta

        rota = getattr(requisicao, "resolver_match", None)
        if (
            rota
            and rota.url_name == "foto-produto-publica"
            and resposta.status_code == 200
        ):
            return resposta

        add_never_cache_headers(resposta)
        resposta["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        if caminho.startswith("/api/"):
            resposta["Referrer-Policy"] = "no-referrer"
        return resposta

    return aplicar


class RegistroHttpSeguro(logging.Formatter):
    """Usa somente metadados. A mensagem e o traceback podem conter dados do cliente."""

    def format(self, record):
        requisicao = getattr(record, "request", None)
        rota = getattr(requisicao, "resolver_match", None)
        metodo = getattr(requisicao, "method", None)
        if metodo not in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            metodo = "-"
        status = getattr(record, "status_code", None)
        if not isinstance(status, int) or not 100 <= status <= 599:
            status = "-"
        erro = type(record.exc_info[1]).__name__ if record.exc_info else "-"
        return (
            f"{record.levelname} {record.name} status={status} metodo={metodo} "
            f"rota={getattr(rota, 'url_name', None) or '-'} erro={erro}"
        )
