from .base import *  # noqa: F403
from .base import env

DEBUG = False
SECRET_KEY = env("SECRET_KEY")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS")
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])
STATIC_ROOT = env("STATIC_ROOT", default="/aplicacao/estaticos")

url_cache = env("CACHE_URL", default="")
if url_cache:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": url_cache,
            "KEY_PREFIX": "belo-producao",
        }
    }

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# Somente marcos operacionais; mensagens, telefones e credenciais não entram no log.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"mensagens_console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "mensagens": {
            "handlers": ["mensagens_console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
