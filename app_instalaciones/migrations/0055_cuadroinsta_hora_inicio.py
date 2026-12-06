from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("app_instalaciones", "0054_completar_bodega_instalaciones")]
    operations = [
        migrations.AddField(
            model_name="cuadroinsta", name="hora_inicio",
            field=models.TimeField(blank=True, null=True, verbose_name="Hora de inicio"),
        ),
    ]
