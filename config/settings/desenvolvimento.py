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
GATEWAY_PIX = env("GATEWAY_PIX", default="falso")  # noqa: F405
SEGREDO_WEBHOOK_PAGAMENTOS = env(  # noqa: F405
    "SEGREDO_WEBHOOK_PAGAMENTOS", default="segredo-local-de-desenvolvimento"
)
