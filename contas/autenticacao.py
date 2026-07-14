from rest_framework.authentication import SessionAuthentication


class AutenticacaoSessao(SessionAuthentication):
    def authenticate_header(self, request) -> str:
        # O cabeçalho faz o DRF responder 401 quando a sessão não existe.
        return "Sessao"
