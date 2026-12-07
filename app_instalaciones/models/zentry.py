from django.db import models
from django.conf import settings


class AtencionZentry(models.Model):
    version = models.PositiveSmallIntegerField()
    registro = models.CharField(max_length=100)
    tecnico = models.ForeignKey("Tecnico", on_delete=models.PROTECT)
    inicio = models.DateTimeField(db_index=True)
    fin = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["version", "registro"], name="zentry_registro_version_unico")]


class NovedadZentry(models.Model):
    DESVINCULACION = "DESVINCULACION"
    VINCULACION = "VINCULACION"
    NOVEDADES_LABORALES = (VINCULACION, DESVINCULACION)
    MOTIVOS = [("INCAPACIDAD", "Incapacidad"), ("PERMISO", "Permiso"),
               ("VACACIONES", "Vacaciones"), (DESVINCULACION, "Desvinculación laboral"),
               (VINCULACION, "Vinculación laboral")]
    tecnico = models.ForeignKey("Tecnico", on_delete=models.CASCADE)
    motivo = models.CharField(max_length=15, choices=MOTIVOS)
    desde = models.DateField()
    hasta = models.DateField()

    class Meta:
        ordering = ["-desde", "-pk"]


class TiempoManualZentry(models.Model):
    tecnico = models.ForeignKey("Tecnico", on_delete=models.PROTECT)
    fecha = models.DateField(db_index=True)
    segundos = models.PositiveIntegerField()
    nota = models.TextField()
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tecnico", "fecha"], name="zentry_tiempo_manual_dia_unico")]
