import uuid

import django.db.models.deletion
import django.db.models.manager
from django.db import migrations, models

import marketing.models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("unidades", "0011_cupom_frete_gratis"),
    ]

    operations = [
        migrations.CreateModel(
            name="Campanha",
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
                ("criado_em", models.DateTimeField(auto_now_add=True)),
                ("atualizado_em", models.DateTimeField(auto_now=True)),
                ("chave", models.UUIDField()),
                ("assunto", models.CharField(max_length=120)),
                ("mensagem", models.TextField(max_length=1600)),
                ("segmento", models.CharField(max_length=16)),
                ("percentual", models.PositiveSmallIntegerField(null=True)),
                ("frete_gratis", models.BooleanField(default=False)),
                ("ativa", models.BooleanField(default=True)),
                (
                    "unidade",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="unidades.unidade",
                    ),
                ),
            ],
            managers=[
                ("objetos", django.db.models.manager.Manager()),
            ],
        ),
        migrations.CreateModel(
            name="Inscricao",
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
                ("criado_em", models.DateTimeField(auto_now_add=True)),
                ("atualizado_em", models.DateTimeField(auto_now=True)),
                (
                    "canal",
                    models.CharField(
                        choices=[("email", "E-mail"), ("whatsapp", "WhatsApp")],
                        max_length=10,
                    ),
                ),
                ("destino", models.CharField(max_length=254)),
                ("nome", models.CharField(blank=True, max_length=100)),
                ("telefone", models.CharField(blank=True, max_length=16)),
                ("aniversario", models.CharField(blank=True, max_length=5)),
                ("versao", models.UUIDField(default=uuid.uuid4)),
                ("consentimento", models.CharField(max_length=64)),
                ("solicitada_em", models.DateTimeField()),
                ("confirmacao", models.CharField(blank=True, max_length=16)),
                ("confirmada_em", models.DateTimeField(null=True)),
                ("revogada_em", models.DateTimeField(null=True)),
                (
                    "unidade",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="unidades.unidade",
                    ),
                ),
            ],
            managers=[
                ("objetos", django.db.models.manager.Manager()),
            ],
        ),
        migrations.CreateModel(
            name="Envio",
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
                ("criado_em", models.DateTimeField(auto_now_add=True)),
                ("atualizado_em", models.DateTimeField(auto_now=True)),
                ("versao", models.UUIDField()),
                ("titular", models.CharField(max_length=64)),
                ("ano", models.PositiveSmallIntegerField()),
                ("estado", models.CharField(default="pendente", max_length=16)),
                (
                    "codigo",
                    models.CharField(
                        default=marketing.models.gerar_cupom, max_length=40, unique=True
                    ),
                ),
                ("enviado_em", models.DateTimeField(null=True)),
                (
                    "campanha",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="envios",
                        to="marketing.campanha",
                    ),
                ),
                (
                    "unidade",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="unidades.unidade",
                    ),
                ),
                (
                    "inscricao",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="marketing.inscricao",
                    ),
                ),
            ],
            managers=[
                ("objetos", django.db.models.manager.Manager()),
            ],
        ),
        migrations.AddConstraint(
            model_name="campanha",
            constraint=models.UniqueConstraint(
                fields=("unidade", "chave"), name="marketing_campanha_unica"
            ),
        ),
        migrations.AddConstraint(
            model_name="campanha",
            constraint=models.UniqueConstraint(
                condition=models.Q(("ativa", True), ("segmento", "aniversario")),
                fields=("unidade",),
                name="marketing_um_aniversario",
            ),
        ),
        migrations.AddConstraint(
            model_name="inscricao",
            constraint=models.UniqueConstraint(
                fields=("unidade", "canal", "destino"), name="marketing_destino_unico"
            ),
        ),
        migrations.AddIndex(
            model_name="envio",
            index=models.Index(
                fields=["unidade", "estado", "id"], name="marketing_fila"
            ),
        ),
        migrations.AddConstraint(
            model_name="envio",
            constraint=models.UniqueConstraint(
                fields=("campanha", "inscricao", "ano"),
                name="marketing_um_envio_por_ano",
            ),
        ),
    ]
