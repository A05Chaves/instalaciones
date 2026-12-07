from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from app_instalaciones.models import Ciudad, DecisionSalidaNoConforme, Mantenimiento, ReglaSalidaNoConforme


class SalidasNoConformesTests(TestCase):
    def test_matriz_demora_y_revision_manual(self):
        self.client.force_login(User.objects.create_superuser("admin_snc"))
        self.assertEqual(ReglaSalidaNoConforme.objects.count(), 11)
        config = reverse("configuracion_salidas_no_conformes")
        self.assertContains(self.client.get(config), "F. Comunicación")
        regla = ReglaSalidaNoConforme.objects.get(tipo_falla="F.COMUNICACION")
        self.assertEqual(self.client.post(config, {
            "regla": regla.pk, "nombre": regla.nombre, "tipo_falla": regla.tipo_falla,
            "plazo_horas": "24", "accion_demora": "REVISAR", "activa": "on",
        }).status_code, 302)
        m = Mantenimiento.objects.create(
            cliente="Cliente", codigo="10", direccion="Calle", numero_ticket="SNC-1",
            tipo_falla=regla.tipo_falla,
            fecha_programada=timezone.localdate() - timedelta(days=3),
            fecha_creacion_servicio=timezone.now() - timedelta(hours=40),
        )
        url = reverse("revisar_salida_no_conforme", args=[m.pk])
        tabla = reverse("listar_mantenimientos")
        listado = self.client.get(tabla, {"buscar": "SNC-1"})
        self.assertContains(listado, url)
        self.assertContains(listado, "Por verificar")
        m.ciudad = "Ipiales"
        m.save(update_fields=["ciudad"])
        Ciudad.objects.create(nombre="Tumaco")
        especifica = self.client.post(config, {
            "nombre": "F. Comunicación Ipiales", "tipo_falla": regla.tipo_falla,
            "ciudades": ["Ipiales", "Tumaco"], "plazo_horas": "72", "accion_demora": "REVISAR", "activa": "on",
        })
        self.assertEqual(especifica.status_code, 302)
        self.assertContains(self.client.get(url), "Sin marca")
        m.ciudad = "Tumaco"
        m.save(update_fields=["ciudad"])
        self.assertContains(self.client.get(url), "Sin marca")
        m.ciudad = "Pasto"
        m.save(update_fields=["ciudad"])
        self.assertContains(self.client.get(url), "Por verificar")
        self.assertEqual(self.client.post(url, {
            "regla": regla.pk, "estado": "CONFIRMADA", "nota": "Validado por supervisión",
        }).status_code, 302)
        self.assertTrue(DecisionSalidaNoConforme.objects.filter(mantenimiento=m, estado="CONFIRMADA").exists())
        self.assertContains(self.client.get(tabla, {"buscar": "SNC-1"}), "Salida no conforme")
        respuesta = self.client.get(reverse("dashboard_instalaciones"), {"seccion": "salidas_no_conformes"})
        self.assertContains(respuesta, "SNC-1")
        self.assertEqual(dict(respuesta.context["conteos"])["Confirmada"], 1)
