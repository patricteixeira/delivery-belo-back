# Gerado pelo Django 5.2.16 em 2026-07-14 16:17

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("unidades", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="VinculoUsuarioUnidade",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "papel",
                    models.CharField(
                        choices=[
                            ("admin_geral", "Administrador geral"),
                            ("gerente_unidade", "Gerente da unidade"),
                            ("atendente", "Atendente"),
                        ],
                        max_length=24,
                    ),
                ),
                ("ativo", models.BooleanField(default=True)),
                ("criado_em", models.DateTimeField(auto_now_add=True)),
                ("atualizado_em", models.DateTimeField(auto_now=True)),
                (
                    "unidade",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="vinculos_usuarios",
                        to="unidades.unidade",
                    ),
                ),
                (
                    "usuario",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="vinculos_unidades",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "vínculo entre usuário e unidade",
                "verbose_name_plural": "vínculos entre usuários e unidades",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("usuario", "unidade"),
                        name="vinculo_usuario_unidade_unico",
                    )
                ],
            },
        ),
    ]
