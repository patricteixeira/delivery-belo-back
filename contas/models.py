from django.contrib.auth.models import AbstractUser


class Usuario(AbstractUser):
    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"
