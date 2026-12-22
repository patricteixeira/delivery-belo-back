from datetime import datetime
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parents[2]

env = environ.Env(
    DEBUG=(bool, False),
)

arquivo_ambiente = BASE_DIR / ".env"
if arquivo_ambiente.exists():
    environ.Env.read_env(arquivo_ambiente)

SECRET_KEY = env(
    "SECRET_KEY",
    default="",
)
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env.list(
    "ALLOWED_HOSTS",
    default=["localhost", "127.0.0.1", "testserver"],
)

INSTALLED_APPS = [
    "contas.apps.ConfiguracaoAdmin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "contas.apps.ContasConfig",
    "unidades.apps.UnidadesConfig",
    "cardapio.apps.CardapioConfig",
    "pedidos.apps.PedidosConfig",
    "execucao.apps.ExecucaoConfig",
    "pagamentos.apps.PagamentosConfig",
    "clientes.apps.ClientesConfig",
    "marketing",
    "auditoria.apps.AuditoriaConfig",
    "mensagens.apps.MensagensConfig",
]

MIDDLEWARE = [
    "config.privacidade.proteger_respostas",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "auditoria.middleware.AuditoriaAdministrativaMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {"default": env.db("DATABASE_URL")}

CELERY_BROKER_URL = env("REDIS_URL", default="redis://redis:6379/0")
CELERY_RESULT_BACKEND = None
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_TIMEZONE = "America/Sao_Paulo"
MARKETING_SOMENTE_META = True
MARKETING_CHAVE = env("MARKETING_CHAVE", default="")
MARKETING_REMETENTE = env("MARKETING_REMETENTE", default="")
EMAIL_HOST = env("MARKETING_SMTP_HOST", default="")
EMAIL_PORT = env.int("MARKETING_SMTP_PORTA", default=587)
EMAIL_HOST_USER = env("MARKETING_SMTP_USUARIO", default="")
EMAIL_HOST_PASSWORD = env("MARKETING_SMTP_SENHA", default="")
EMAIL_USE_SSL = EMAIL_PORT == 465
EMAIL_USE_TLS = not EMAIL_USE_SSL
EMAIL_TIMEOUT = 4

CELERY_BEAT_SCHEDULE = {
    "expirar-visitas": {
        "task": "marketing.tarefas.expirar_visitas",
        "schedule": 3600.0,
    },
    "processar-marketing": {
        "task": "marketing.tarefas.processar_marketing",
        "schedule": 10.0,
        "options": {"expires": 9},
    },
    "consultar-eventos-ifood": {
        "task": "pedidos.tarefas.consultar_eventos_ifood",
        "schedule": 30.0,
        "options": {"expires": 29},
    },
    "solicitar-entregas-ifood": {
        "task": "pedidos.tarefas.solicitar_entregas_ifood",
        "schedule": 30.0,
    },
    "verificar-devolucoes": {
        "task": "pagamentos.tarefas.verificar_devolucoes",
        "schedule": 300.0,
    },
    "expirar-pagamentos": {
        "task": "pagamentos.tarefas.expirar_pagamentos_pendentes",
        "schedule": 60.0,
    },
    "verificar-pagamentos": {
        "task": "pagamentos.tarefas.verificar_pagamentos_pendentes",
        "schedule": 300.0,
        "kwargs": {"metodo": "cartao_credito"},
    },
    "verificar-pix": {
        "task": "pagamentos.tarefas.verificar_pix_pendentes",
        "schedule": 30.0,
        "options": {"expires": 25},
    },
}

# Provedor de Pix. Vazio impede a aplicação de operar pagamento, que é o
# comportamento desejado enquanto a decisão do gateway não sair (D-016).
GATEWAY_PIX = env("GATEWAY_PIX", default="")
PAGBANK_AMBIENTE = env("PAGBANK_AMBIENTE", default="sandbox")
PAGBANK_TOKEN = env("PAGBANK_TOKEN", default="")
PAGBANK_URL_WEBHOOK = env("PAGBANK_URL_WEBHOOK", default="")
PAGBANK_CHAVE_PUBLICA_CARTAO = env("PAGBANK_CHAVE_PUBLICA_CARTAO", default="")
GOOGLE_ROUTES_CHAVE = env("GOOGLE_ROUTES_CHAVE", default="")
AMAZON_LOCATION_CHAVE = env("AMAZON_LOCATION_CHAVE", default="")
IFOOD_ENTREGA_AUTOMATICA_UNIDADE = env("IFOOD_ENTREGA_AUTOMATICA_UNIDADE", default="")
IFOOD_LOJA_ID = env("IFOOD_LOJA_ID", default="")
IFOOD_APLICATIVO_ID = env("IFOOD_APLICATIVO_ID", default="")
IFOOD_APLICATIVO_SEGREDO = env("IFOOD_APLICATIVO_SEGREDO", default="")
PAGBANK_CHAVE_PUBLICA_WEBHOOK = env("PAGBANK_CHAVE_PUBLICA_WEBHOOK", default="")
PERMITIR_PAGBANK_SANDBOX = False
PERMITIR_GATEWAY_PIX_FALSO = False
AMBIENTE_HOMOLOGACAO = False
UNIDADES_CHECKOUT_PUBLICO = env.list("UNIDADES_CHECKOUT_PUBLICO", default=[])
# Exceção com data de fim. O expediente semanal continua sendo o da unidade.
CARDAPIO_BH_MANUTENCAO = tuple(
    datetime.fromisoformat(momento)
    for momento in env.list("CARDAPIO_BH_MANUTENCAO", default=[])
)
if CARDAPIO_BH_MANUTENCAO and (
    len(CARDAPIO_BH_MANUTENCAO) != 2
    or any(momento.utcoffset() is None for momento in CARDAPIO_BH_MANUTENCAO)
    or CARDAPIO_BH_MANUTENCAO[0] >= CARDAPIO_BH_MANUTENCAO[1]
):
    raise ImproperlyConfigured(
        "CARDAPIO_BH_MANUTENCAO deve conter início e fim em ISO 8601, com fuso."
    )
PIX_TTL_SEGUNDOS = env.int("PIX_TTL_SEGUNDOS", default=1800)
SEGREDO_WEBHOOK_PAGAMENTOS = env("SEGREDO_WEBHOOK_PAGAMENTOS", default="")

# Canal do bot de WhatsApp. Vazio desliga o bot; o falso nunca sai do servidor e
# só vale fora de produção.
CANAL_WHATSAPP = env("CANAL_WHATSAPP", default="")
PERMITIR_CANAL_WHATSAPP_FALSO = False
SEGREDO_WEBHOOK_WHATSAPP = env("SEGREDO_WEBHOOK_WHATSAPP", default="")
TOKEN_VERIFICACAO_WHATSAPP = env("TOKEN_VERIFICACAO_WHATSAPP", default="")
TOKEN_ACESSO_WHATSAPP = env("TOKEN_ACESSO_WHATSAPP", default="")
IDENTIFICADOR_NUMERO_WHATSAPP = env("IDENTIFICADOR_NUMERO_WHATSAPP", default="")
VERSAO_API_WHATSAPP = env("VERSAO_API_WHATSAPP", default="")
# Origem do site público usada nos links que o bot envia.
ORIGEM_SITE_PUBLICO = env("ORIGEM_SITE_PUBLICO", default="http://localhost:3000")

AUTH_USER_MODEL = "contas.Usuario"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "config.csrf.responder_falha_csrf"
CORS_ALLOW_CREDENTIALS = True

REST_FRAMEWORK = {
    # Sem proxy explicitamente configurado, cabeçalhos do cliente não definem o IP.
    "NUM_PROXIES": env.int("NUM_PROXIES", default=0),
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "contas.autenticacao.AutenticacaoSessao",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "autenticacao": "5/min",
        "marketing": "15/min",
        "visitas": "60/min",
        "historico_marketing": "60/min",
        "checkout": "10/min",
        "cotacao_checkout": "20/min",
        "cliente": "20/min",
        "emissao_link": "5/min",
    },
    "EXCEPTION_HANDLER": "config.excecoes.tratar_excecao_api",
}

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DIRETORIO_FOTOS = env("DIRETORIO_FOTOS", default=str(BASE_DIR / "midia"))
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
