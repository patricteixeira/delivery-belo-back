from django.apps import AppConfig
from django.contrib.admin.apps import AdminConfig


class ContasConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "contas"
    verbose_name = "Contas"


class ConfiguracaoAdmin(AdminConfig):
    default_site = "contas.acesso_admin.AdminBelo"
