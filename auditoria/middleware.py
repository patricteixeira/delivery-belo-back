from django.db import transaction

from unidades.models import Unidade

from . import servicos


class AuditoriaAdministrativaMiddleware:
    """A gravação da mudança e de sua evidência compartilham a transação.

    Não grava corpo HTTP, cookies, cabeçalhos ou respostas com links pessoais.
    A trava da unidade serializa as escritas administrativas e seus snapshots.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        prefixo = "/api/administracao/unidades/bh/"
        if (
            request.method not in ("POST", "PUT", "PATCH", "DELETE")
            or not request.path.startswith(prefixo)
            or not request.user.is_authenticated
            or request.path.startswith(f"{prefixo}impressao/")
            # Mensagens fictícias de teste, não alterações administrativas.
            or request.path.startswith(f"{prefixo}whatsapp-simulado/")
        ):
            return self.get_response(request)
        with transaction.atomic():
            unidade = (
                Unidade.objects.select_for_update()
                .filter(
                    slug="bh",
                    ativo=True,
                    vinculos_usuarios__usuario=request.user,
                    vinculos_usuarios__ativo=True,
                )
                .first()
            )
            if unidade is None:
                return self.get_response(request)
            partes = request.path[len(prefixo) :].strip("/").split("/")
            recurso = partes[0]
            codigo = int(partes[1]) if len(partes) > 1 and partes[1].isdigit() else None
            antes = servicos.fotografar_recurso(unidade, recurso, codigo)
            resposta = self.get_response(request)
            if not 200 <= resposta.status_code < 300:
                transaction.set_rollback(True)
                return resposta
            if codigo is None and isinstance(getattr(resposta, "data", None), dict):
                codigo = resposta.data.get("id")
            depois = servicos.fotografar_recurso(unidade, recurso, codigo)
            acao = {
                "POST": "criacao",
                "PUT": "alteracao",
                "PATCH": "alteracao",
                "DELETE": "exclusao",
            }[request.method]
            if partes[-1] == "link-cliente":
                acao = "emissao_link"
            elif partes[-1] in ("aceitar", "reenviar-comanda", "desfazer-transicao"):
                acao = "alteracao"
            elif partes[-1] == "foto":
                acao = (
                    "remocao_foto" if request.method == "DELETE" else "alteracao_foto"
                )
            servicos.registrar_evento(
                unidade=unidade,
                usuario=request.user,
                acao=acao,
                recurso=recurso,
                recurso_id=codigo,
                caminho=request.path,
                antes=antes,
                depois=depois,
            )
            return resposta
