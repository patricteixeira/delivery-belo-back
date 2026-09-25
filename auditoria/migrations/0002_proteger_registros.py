from django.db import migrations


def proteger(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            CREATE FUNCTION impedir_alteracao_auditoria() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'Registros de auditoria sao imutaveis';
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER auditoria_imutavel BEFORE UPDATE OR DELETE
            ON auditoria_eventoauditoria FOR EACH ROW
            EXECUTE FUNCTION impedir_alteracao_auditoria();
        """)


def desproteger(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "DROP TRIGGER auditoria_imutavel ON auditoria_eventoauditoria; DROP FUNCTION impedir_alteracao_auditoria();"
        )


class Migration(migrations.Migration):
    dependencies = [("auditoria", "0001_initial")]
    operations = [migrations.RunPython(proteger, desproteger)]
