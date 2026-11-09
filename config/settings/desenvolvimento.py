from django.core.exceptions import ImproperlyConfigured

from scripts.segredos_locais import validar_segredo

from .base import *  # noqa: F403

ORIGENS_FRONTEND_LOCAL = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

CORS_ALLOWED_ORIGINS = env.list(  # noqa: F405
    "CORS_ALLOWED_ORIGINS",
    default=ORIGENS_FRONTEND_LOCAL,
)
CSRF_TRUSTED_ORIGINS = env.list(  # noqa: F405
    "CSRF_TRUSTED_ORIGINS",
    default=ORIGENS_FRONTEND_LOCAL,
)

# Sem provedor real, o falso é o único caminho — e ele nunca sai daqui.
PERMITIR_GATEWAY_PIX_FALSO = True
PERMITIR_PAGBANK_SANDBOX = True
GATEWAY_PIX = env("GATEWAY_PIX", default="falso")  # noqa: F405
SEGREDO_WEBHOOK_PAGAMENTOS = env(  # noqa: F405
    "SEGREDO_WEBHOOK_PAGAMENTOS", default=""
)
# O bot conversa pelo simulador até o número ser vinculado à Meta.
PERMITIR_CANAL_WHATSAPP_FALSO = True
CANAL_WHATSAPP = env("CANAL_WHATSAPP", default="falso")  # noqa: F405

try:
    validar_segredo("SECRET_KEY", SECRET_KEY)  # noqa: F405
    validar_segredo("SEGREDO_WEBHOOK_PAGAMENTOS", SEGREDO_WEBHOOK_PAGAMENTOS)
    validar_segredo("DATABASE_URL", DATABASES["default"].get("PASSWORD", ""))  # noqa: F405
    if DATABASES["default"].get("USER") != "belocafe_aplicacao":  # noqa: F405
        raise ValueError("DATABASE_URL deve usar a conta restrita belocafe_aplicacao.")
except ValueError as erro:
    raise ImproperlyConfigured(str(erro)) from None
