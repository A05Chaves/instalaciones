from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


ETAPAS = [
    ("PROSPECTO", "Prospecto"),
    ("CONTACTADO", "Contactado"),
    ("VISITA_PROGRAMADA", "Visita programada"),
    ("VISITA_REALIZADA", "Visita realizada"),
    ("PROPUESTA", "Propuesta en preparación"),
    ("FORECAST", "Forecast"),
    ("NEGOCIACION", "Negociación"),
    ("GANADA", "Ganada"),
    ("PERDIDA", "Perdida"),
]


def crear_rol_comercial(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.get_or_create(name="Comercial")


class Migration(migrations.Migration):

    dependencies = [
        ("app_instalaciones", "0050_cotizacion_numero_pedido"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="ejecutivo",
            name="usuario",
            field=models.OneToOneField(
                blank=True,
                help_text="Usuario que ingresará al portal comercial móvil.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="perfil_ejecutivo",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterModelOptions(
            name="visitacomercialfonel",
            options={
                "ordering": ["-fecha_visita", "-pk"],
                "verbose_name": "Visita comercial FUNEL",
                "verbose_name_plural": "Visitas comerciales FUNEL",
            },
        ),
        migrations.CreateModel(
            name="GestionComercial",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("tipo", models.CharField(choices=[("LLAMADA", "Llamada"), ("VISITA", "Visita"), ("WHATSAPP", "WhatsApp"), ("CORREO", "Correo"), ("REUNION", "Reunión"), ("OTRO", "Otro")], max_length=20)),
                ("nota", models.TextField()),
                ("etapa_anterior", models.CharField(blank=True, choices=ETAPAS, max_length=30)),
                ("etapa_nueva", models.CharField(blank=True, choices=ETAPAS, max_length=30)),
                ("proxima_gestion", models.DateField(blank=True, null=True)),
                ("fecha", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("oportunidad", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="gestiones", to="app_instalaciones.visitacomercialfonel")),
                ("usuario", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="gestiones_comerciales_registradas", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "gestión comercial",
                "verbose_name_plural": "gestiones comerciales",
                "ordering": ["-fecha", "-pk"],
            },
        ),
        migrations.RunPython(crear_rol_comercial, migrations.RunPython.noop),
    ]
