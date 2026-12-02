from django.db import migrations
from django.db.models import Case, F, Q, Value, When


def limpiar_ordenes_invalidas(apps, schema_editor):
    Mantenimiento = apps.get_model("app_instalaciones", "Mantenimiento")
    registros = Mantenimiento.objects.using(schema_editor.connection.alias).filter(
        Q(orden__iexact="none") | Q(orden__iexact="null")
    )
    # No emitir señales de auditoría para los modelos históricos.
    registros.update(
        orden=None,
        fecha_orden=None,
        orden_registrada_por_id=None,
        estado_operativo=Case(
            When(estado_operativo="FINALIZADO", fin_tecnico__isnull=False,
                 then=Value("PENDIENTE_OMT")),
            When(estado_operativo="FINALIZADO", then=Value("PENDIENTE")),
            default=F("estado_operativo"),
        ),
    )


class Migration(migrations.Migration):

    dependencies = [
        ("app_instalaciones", "0048_cotizacion_enviado_por"),
    ]

    operations = [
        migrations.RunPython(
            limpiar_ordenes_invalidas,
            migrations.RunPython.noop,
        ),
    ]
