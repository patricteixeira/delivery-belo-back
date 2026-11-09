"""Ambiente online de testes; nunca selecionar para receber pagamentos reais."""

from django.core.exceptions import ImproperlyConfigured

from .producao import *  # noqa: F403
from .producao import ALLOWED_HOSTS, PAGBANK_AMBIENTE, SECRET_KEY, env

if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5:
    raise ImproperlyConfigured("SECRET_KEY deve ter pelo menos 50 caracteres variados.")

if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("ALLOWED_HOSTS deve listar os hosts de homologação.")

GATEWAY_PIX = env("GATEWAY_PIX")
if GATEWAY_PIX not in {"falso", "pagbank"}:
    raise ImproperlyConfigured("Homologação exige GATEWAY_PIX=falso ou pagbank.")
if GATEWAY_PIX == "pagbank" and PAGBANK_AMBIENTE != "sandbox":
    raise ImproperlyConfigured("Homologação do PagBank exige ambiente sandbox.")
PERMITIR_GATEWAY_PIX_FALSO = True
PERMITIR_PAGBANK_SANDBOX = True
AMBIENTE_HOMOLOGACAO = True

# O canal Meta permite testar mensagens reais mantendo o Pix simulado.
CANAL_WHATSAPP = env("CANAL_WHATSAPP", default="falso")
if CANAL_WHATSAPP not in ("falso", "meta"):
    raise ImproperlyConfigured("Homologação exige CANAL_WHATSAPP=falso ou meta.")
PERMITIR_CANAL_WHATSAPP_FALSO = True
ORIGEM_SITE_PUBLICO = env(
    "ORIGEM_SITE_PUBLICO", default=f"https://{env('DOMINIO', default='')}"
)

SEGREDO_WEBHOOK_PAGAMENTOS = env("SEGREDO_WEBHOOK_PAGAMENTOS")
if len(SEGREDO_WEBHOOK_PAGAMENTOS) < 32:
    raise ImproperlyConfigured(
        "SEGREDO_WEBHOOK_PAGAMENTOS deve ter 32 caracteres ou mais."
    )

url_cache = env("CACHE_URL")
if not url_cache.startswith(("redis://", "rediss://")):
    raise ImproperlyConfigured("CACHE_URL deve apontar para o Redis compartilhado.")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": url_cache,
        "KEY_PREFIX": "belo-homologacao",
    }
}

STATIC_ROOT = env("STATIC_ROOT", default="/aplicacao/estaticos")
