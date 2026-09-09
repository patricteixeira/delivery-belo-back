from django.apps import AppConfig


class PagamentosConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "pagamentos"
    verbose_name = "pagamentos"

    def ready(self):
        from django.core.exceptions import ImproperlyConfigured

        from .gateway import GatewayPixIndisponivel, obter_gateway

        try:
            obter_gateway()
        except GatewayPixIndisponivel as erro:
            raise ImproperlyConfigured(str(erro)) from erro
