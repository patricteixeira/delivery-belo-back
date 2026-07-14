# Gerado pelo Django 5.2.16 em 2026-07-14 16:17

from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Unidade",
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
                ("nome", models.CharField(max_length=120)),
                ("slug", models.SlugField(max_length=80, unique=True)),
                ("ativo", models.BooleanField(default=True)),
                (
                    "fuso_horario",
                    models.CharField(default="America/Sao_Paulo", max_length=64),
                ),
                (
                    "identificador_whatsapp",
                    models.CharField(blank=True, default="", max_length=120),
                ),
                ("aceita_retirada", models.BooleanField(default=True)),
                ("aceita_entrega", models.BooleanField(default=True)),
                (
                    "modo_frete",
                    models.CharField(
                        choices=[
                            ("fixo", "Fixo"),
                            ("por_faixa", "Por faixa"),
                            ("gratis", "Grátis"),
                        ],
                        default="fixo",
                        max_length=20,
                    ),
                ),
                (
                    "valor_frete",
                    models.DecimalField(
                        decimal_places=2, default=Decimal("0.00"), max_digits=8
                    ),
                ),
                ("faixas_frete", models.JSONField(blank=True, default=list)),
                (
                    "tempo_estimado_retirada_min",
                    models.PositiveSmallIntegerField(default=20),
                ),
                (
                    "tempo_estimado_entrega_min",
                    models.PositiveSmallIntegerField(default=40),
                ),
                ("criado_em", models.DateTimeField(auto_now_add=True)),
                ("atualizado_em", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "unidade",
                "verbose_name_plural": "unidades",
                "ordering": ["nome"],
            },
        ),
    ]
