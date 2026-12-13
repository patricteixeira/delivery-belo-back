from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("unidades", "0009_unidade_frete_gratis_condicionado")]

    operations = [
        migrations.AddField(
            model_name="unidade",
            name="cardapio_pausado",
            field=models.BooleanField(default=False, db_default=False),
        ),
    ]
