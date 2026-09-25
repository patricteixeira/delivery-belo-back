"""Ambiente online de testes; nunca selecionar para receber pagamentos reais."""

from django.core.exceptions import ImproperlyConfigured

from .producao import *  # noqa: F403
from .producao import ALLOWED_HOSTS, SECRET_KEY, env

if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5:
    raise ImproperlyConfigured("SECRET_KEY deve ter pelo menos 50 caracteres variados.")

if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("ALLOWED_HOSTS deve listar os hosts de homologação.")

GATEWAY_PIX = env("GATEWAY_PIX")
if GATEWAY_PIX != "falso":
    raise ImproperlyConfigured("Homologação exige GATEWAY_PIX=falso.")
PERMITIR_GATEWAY_PIX_FALSO = True
AMBIENTE_HOMOLOGACAO = True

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
