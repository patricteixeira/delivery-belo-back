from django.db import migrations

from unidades.migrations import semear_expediente


def semear(apps, _schema_editor):
    semear_expediente(apps.get_model("unidades", "Unidade"))


def desfazer(apps, _schema_editor):
    apps.get_model("unidades", "Unidade").objects.update(horarios_funcionamento=[])


class Migration(migrations.Migration):
    dependencies = [("unidades", "0003_unidade_endereco_horarios")]

    operations = [migrations.RunPython(semear, desfazer)]
