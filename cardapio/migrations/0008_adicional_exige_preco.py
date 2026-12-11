from django.db import migrations, models


def marcar_adicionais_do_acai(apps, schema_editor):
    Adicional = apps.get_model("cardapio", "Adicional")
    Adicional.objetos.using(schema_editor.connection.alias).filter(
        unidade__slug="bh",
        grupo__produto__unidade__slug="bh",
        grupo__produto__informacoes__id_livemenu="62ec03700f1c3200129ef8e0",
        grupo__nome="Adicionais do açaí",
        nome__in=(
            "Banana",
            "Granola",
            "Leite Ninho",
            "Mel",
            "Morango",
            "Nutella",
            "Ovomaltine",
            "Paçoca",
        ),
    ).update(exige_preco=True)


class Migration(migrations.Migration):
    dependencies = [("cardapio", "0007_produto_percentual_desconto_combo_and_more")]

    operations = [
        migrations.AddField(
            model_name="adicional",
            name="exige_preco",
            field=models.BooleanField(default=False, db_default=False),
        ),
        migrations.RunPython(marcar_adicionais_do_acai, migrations.RunPython.noop),
    ]
