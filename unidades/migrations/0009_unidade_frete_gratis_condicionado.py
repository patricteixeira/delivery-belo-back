from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("unidades", "0008_cupompromocional")]

    operations = [
        migrations.AddField(
            model_name="unidade",
            name="frete_gratis_condicionado",
            field=models.JSONField(blank=True, default=None, null=True),
        ),
    ]
