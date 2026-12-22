from .base import *  # noqa: F403

# Os cenários de e-mail exercitam o modo anterior sem provedor externo.
MARKETING_SOMENTE_META = False

# Valores determinísticos exclusivos deste módulo; nunca usados em desenvolvimento.
SECRET_KEY = "chave-publica-exclusiva-da-suite-de-testes"  # pragma: allowlist secret

CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
CSRF_TRUSTED_ORIGINS = CORS_ALLOWED_ORIGINS

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

# As tarefas rodam no próprio processo do teste: o que se verifica é o efeito no
# domínio, não o transporte do Celery.
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# Sem provedor real, o falso é o único caminho — e ele nunca sai daqui.
GATEWAY_PIX = "falso"
PERMITIR_GATEWAY_PIX_FALSO = True
PERMITIR_PAGBANK_SANDBOX = True
SEGREDO_WEBHOOK_PAGAMENTOS = (
    "segredo-publico-exclusivo-da-suite-de-testes"  # pragma: allowlist secret
)

CANAL_WHATSAPP = "falso"
PERMITIR_CANAL_WHATSAPP_FALSO = True
SEGREDO_WEBHOOK_WHATSAPP = (
    "segredo-whatsapp-exclusivo-da-suite-de-testes"  # pragma: allowlist secret
)
TOKEN_VERIFICACAO_WHATSAPP = "token-verificacao-da-suite"  # pragma: allowlist secret
ORIGEM_SITE_PUBLICO = "https://belo.teste"
