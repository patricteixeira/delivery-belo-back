from django.apps import AppConfig


class MensagensConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "mensagens"
    verbose_name = "mensagens"

    def ready(self):
        from django.conf import settings
        from django.core.exceptions import ImproperlyConfigured

        from .canal import CanalWhatsappIndisponivel, obter_canal

        # Sem canal configurado o bot fica desligado; configurado errado, não sobe.
        if not settings.CANAL_WHATSAPP:
            return
        try:
            obter_canal()
        except CanalWhatsappIndisponivel as erro:
            raise ImproperlyConfigured(str(erro)) from erro
