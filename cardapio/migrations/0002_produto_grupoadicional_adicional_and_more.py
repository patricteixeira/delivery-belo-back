# Gerado pelo Django 5.2.16 em 2026-07-14 16:54

from decimal import Decimal

import django.db.models.deletion
import django.db.models.manager
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("cardapio", "0001_initial"),
        ("unidades", "0002_vinculousuariounidade"),
    ]

    operations = [
        migrations.CreateModel(
            name="Produto",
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
                ("nome", models.CharField(max_length=140)),
                ("descricao", models.TextField(blank=True, default="")),
                ("preco", models.DecimalField(decimal_places=2, max_digits=8)),
                (
                    "chave_foto",
                    models.CharField(blank=True, default="", max_length=240),
                ),
                ("ordem", models.PositiveSmallIntegerField(default=0)),
                ("ativo", models.BooleanField(default=True)),
                ("disponivel", models.BooleanField(default=True)),
                (
                    "categoria",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="produtos",
                        to="cardapio.categoria",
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
            ],
            options={
                "verbose_name": "produto",
                "verbose_name_plural": "produtos",
                "ordering": ["ordem", "nome"],
            },
            managers=[
                ("objetos", django.db.models.manager.Manager()),
            ],
        ),
        migrations.CreateModel(
            name="GrupoAdicional",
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
                ("nome", models.CharField(max_length=100)),
                ("minimo_selecoes", models.PositiveSmallIntegerField(default=0)),
                ("maximo_selecoes", models.PositiveSmallIntegerField()),
                (
                    "unidade",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="unidades.unidade",
                    ),
                ),
                (
                    "produto",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="grupos_adicionais",
                        to="cardapio.produto",
                    ),
                ),
            ],
            options={
                "verbose_name": "grupo de adicionais",
                "verbose_name_plural": "grupos de adicionais",
                "ordering": ["nome"],
            },
            managers=[
                ("objetos", django.db.models.manager.Manager()),
            ],
        ),
        migrations.CreateModel(
            name="Adicional",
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
                ("nome", models.CharField(max_length=100)),
                (
                    "acrescimo_preco",
                    models.DecimalField(decimal_places=2, max_digits=8),
                ),
                ("disponivel", models.BooleanField(default=True)),
                (
                    "unidade",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="unidades.unidade",
                    ),
                ),
                (
                    "grupo",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="adicionais",
                        to="cardapio.grupoadicional",
                    ),
                ),
            ],
            options={
                "verbose_name": "adicional",
                "verbose_name_plural": "adicionais",
                "ordering": ["nome"],
                "indexes": [
                    models.Index(
                        fields=["unidade", "grupo", "disponivel"],
                        name="adicional_unidade_grupo_idx",
                    )
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("acrescimo_preco__gte", Decimal("0.00"))),
                        name="adicional_acrescimo_nao_negativo",
                    ),
                    models.UniqueConstraint(
                        fields=("unidade", "grupo", "nome"),
                        name="adicional_nome_unico_no_grupo",
                    ),
                ],
            },
            managers=[
                ("objetos", django.db.models.manager.Manager()),
            ],
        ),
        migrations.AddIndex(
            model_name="produto",
            index=models.Index(
                fields=["unidade", "categoria", "ativo", "disponivel", "ordem"],
                name="produto_cardapio_unidade_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="produto",
            constraint=models.CheckConstraint(
                condition=models.Q(("preco__gte", Decimal("0.00"))),
                name="produto_preco_nao_negativo",
            ),
        ),
        migrations.AddConstraint(
            model_name="produto",
            constraint=models.UniqueConstraint(
                fields=("unidade", "categoria", "nome"),
                name="produto_nome_unico_na_categoria",
            ),
        ),
        migrations.AddConstraint(
            model_name="grupoadicional",
            constraint=models.CheckConstraint(
                condition=models.Q(("maximo_selecoes__gte", 1)),
                name="grupo_maximo_selecoes_positivo",
            ),
        ),
        migrations.AddConstraint(
            model_name="grupoadicional",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("minimo_selecoes__lte", models.F("maximo_selecoes"))
                ),
                name="grupo_limites_selecao_coerentes",
            ),
        ),
        migrations.AddConstraint(
            model_name="grupoadicional",
            constraint=models.UniqueConstraint(
                fields=("unidade", "produto", "nome"),
                name="grupo_nome_unico_no_produto",
            ),
        ),
    ]
