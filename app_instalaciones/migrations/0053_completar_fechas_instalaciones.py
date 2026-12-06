from datetime import timedelta

from django.db import migrations, models
from django.db.models.functions import Coalesce


def completar_inicios(apps, schema_editor):
    Instalacion = apps.get_model("app_instalaciones", "CuadroInsta")
    instalaciones = Instalacion.objects.using(schema_editor.connection.alias)
    faltantes = instalaciones.filter(
        estado__iexact="LEGALIZADO", fecha_inicio__isnull=True,
    ).annotate(termina=Coalesce("fecha_terminacion", "finaliza")).filter(termina__isnull=False)
    for pk, termina in faltantes.values_list("pk", "termina").iterator():
        instalaciones.filter(pk=pk, fecha_inicio__isnull=True).update(
            fecha_inicio=termina - timedelta(days=1),
            fecha_terminacion=termina,
            dias_cotizados=1,
        )


class Migration(migrations.Migration):
    dependencies = [("app_instalaciones", "0052_acta_videovigilancia")]
    operations = [
        migrations.AlterField(
            model_name="cuadroinsta",
            name="dias_cotizados",
            field=models.IntegerField(blank=True, default=1, null=True),
        ),
        migrations.RunPython(completar_inicios, migrations.RunPython.noop),
    ]
