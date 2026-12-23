from datetime import timedelta
from hashlib import sha256

from django.core.cache import cache
from django.utils import timezone


def chave_consulta_pix(identificador):
    return "pix:falha:" + sha256(identificador.encode()).hexdigest()


def pagamento_em_atraso(pagamentos):
    limite = timezone.now() - timedelta(minutes=1)
    chaves = []
    for identificador, expiracao in pagamentos.values_list(
        "identificador_gateway", "expira_em"
    ):
        if expiracao < limite:
            return True
        chaves.append(chave_consulta_pix(identificador))
    return bool(chaves and cache.get_many(chaves))
