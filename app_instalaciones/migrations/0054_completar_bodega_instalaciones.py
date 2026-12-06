from django.db import migrations


def completar_bodega_y_dias(apps, schema_editor):
    Instalacion = apps.get_model("app_instalaciones", "CuadroInsta")
    instalaciones = Instalacion.objects.using(schema_editor.connection.alias)
    instalaciones.filter(estado__iexact="LEGALIZADO").exclude(
        en_bodega="SI"
    ).update(en_bodega="SI")
    instalaciones.filter(dias_cotizados__isnull=True).update(dias_cotizados=1)


class Migration(migrations.Migration):
    dependencies = [("app_instalaciones", "0053_completar_fechas_instalaciones")]
    operations = [
        migrations.RunPython(completar_bodega_y_dias, migrations.RunPython.noop),
    ]
