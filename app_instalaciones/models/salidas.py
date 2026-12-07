from django.conf import settings
from django.db import models


class ReglaSalidaNoConforme(models.Model):
    ACCIONES = [
        ("NO_MARCAR", "No marcar por demora"),
        ("REVISAR", "Por verificar"),
        ("CONFIRMAR", "Marcar automáticamente como no conforme"),
    ]
    nombre = models.CharField(max_length=120, unique=True)
    tipo_falla = models.CharField(max_length=20, blank=True)
    ciudad = models.CharField(max_length=50, blank=True, default="")
    ciudades = models.JSONField(default=list, blank=True)
    criterio = models.TextField(blank=True)
    plazo_horas = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    accion_demora = models.CharField(max_length=10, choices=ACCIONES, default="NO_MARCAR")
    dias_reincidencia = models.PositiveIntegerField(null=True, blank=True)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class DecisionSalidaNoConforme(models.Model):
    ESTADOS = [("CONFIRMADA", "Confirmada"), ("DESCARTADA", "Descartada")]
    mantenimiento = models.OneToOneField("Mantenimiento", on_delete=models.CASCADE, related_name="decision_snc")
    regla = models.ForeignKey(ReglaSalidaNoConforme, null=True, blank=True, on_delete=models.PROTECT)
    estado = models.CharField(max_length=12, choices=ESTADOS)
    nota = models.TextField()
    evidencia = models.JSONField(default=list, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    fecha = models.DateTimeField(auto_now=True)
