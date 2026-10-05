from django.db import migrations


def ocultar_categorias(apps, schema_editor):
    Categoria = apps.get_model("cardapio", "Categoria")
    Categoria.objetos.filter(
        unidade__slug="bh",
        nome__in=("Entrada", "PRATOS", "SOBREMESA", "Drinks clássicos"),
    ).update(ativo=False)


class Migration(migrations.Migration):
    dependencies = [("cardapio", "0004_foto_personalizada")]
    operations = [migrations.RunPython(ocultar_categorias, migrations.RunPython.noop)]
