from django.conf import settings
from django.db import models


class ActaVideovigilancia(models.Model):
    instalacion = models.ForeignKey("CuadroInsta", on_delete=models.PROTECT)
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    datos = models.JSONField(default=dict)
    entregada = models.DateTimeField(null=True, blank=True)
    legalizada = models.DateTimeField(null=True, blank=True)
    legalizacion = models.JSONField(default=dict, blank=True)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]

    @property
    def estado(self):
        if self.legalizada:
            return "Legalizada"
        if self.entregada:
            return "Pendiente de legalización"
        return "Borrador"
