import json
from io import BytesIO

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from pypdf import PdfReader

from app_instalaciones.models import ActaVideovigilancia, CuadroInsta, Tecnico


class ActasTests(TestCase):
    def test_entrega_y_legalizacion_separadas(self):
        tecnico = User.objects.create_user("tecnico_acta")
        almacen = User.objects.create_user("almacen_acta")
        ajeno = User.objects.create_user("ajeno_acta")
        for usuario in (tecnico, ajeno):
            usuario.groups.add(Group.objects.get(name="Actas Videovigilancia"))
        almacen.groups.add(Group.objects.get(name="Legalizar Actas"))
        ficha = Tecnico.objects.create(nombre="Técnico de prueba", usuario=tecnico)
        orden = CuadroInsta.objects.create(orden="101", cliente="Cliente", tecnico1=ficha)
        self.client.force_login(tecnico)
        self.assertContains(self.client.get(reverse("actas_entrega")), "Videovigilancia")
        self.client.post(reverse("acta_video_nueva"), {"instalacion": orden.pk})
        acta = ActaVideovigilancia.objects.get()
        detalle = reverse("acta_video", args=[acta.pk])
        pdf = reverse("acta_video_pdf", args=[acta.pk])
        self.assertContains(self.client.get(detalle), "Vista preliminar")
        trazo = [[[0.1, 0.2], [0.5, 0.6]]]
        datos = dict(acta.datos, direccion="Calle 1", cargo_entrega="Técnico",
                     documento_entrega="10101", recibe="Cliente", cargo_recibe="Encargado",
                     documento_recibe="20202", pruebas="Grabación correcta",
                     equipos=[dict(tipo="Cámara domo", referencia="REF", serial="SN1",
                                   serial_interno="INV1", ubicacion="Entrada"),
                              dict(tipo="Rack", referencia="REF2", ubicacion="Cuarto técnico",
                                   descripcion="Armario mural sin etiqueta")],
                     firma_entrega=trazo, firma_recibe=trazo)
        def post(accion, contenido):
            return self.client.post(detalle, {"accion": accion, "datos": json.dumps(contenido)})
        self.assertEqual(post("finalizar", dict(datos, equipos=datos["equipos"] * 2)).status_code, 400)
        self.assertEqual(post("finalizar", dict(datos, equipos=[dict(datos["equipos"][1], descripcion="")])).status_code, 400)
        self.assertEqual(post("finalizar", dict(datos, documento_recibe="")).status_code, 400)
        self.assertEqual(post("finalizar", datos).status_code, 302)
        acta.refresh_from_db()
        original = acta.datos
        self.assertEqual(acta.estado, "Pendiente de legalización")
        eliminar = reverse("acta_video_eliminar", args=[acta.pk])
        self.assertEqual(self.client.post(eliminar).status_code, 404)
        borrador = ActaVideovigilancia.objects.create(instalacion=orden, autor=tecnico)
        eliminar_borrador = reverse("acta_video_eliminar", args=[borrador.pk])
        self.assertEqual(self.client.get(eliminar_borrador).status_code, 405)
        self.assertEqual(post("borrador", {}).status_code, 400)
        self.assertEqual(post("legalizar", {"firma": trazo}).status_code, 400)
        self.client.force_login(ajeno)
        self.assertEqual(self.client.get(pdf).status_code, 404)
        self.assertEqual(self.client.post(eliminar_borrador).status_code, 404)
        ajeno.groups.add(Group.objects.create(name="Administrador"))
        self.assertEqual(self.client.post(eliminar_borrador).status_code, 302)
        self.assertFalse(ActaVideovigilancia.objects.filter(pk=borrador.pk).exists())
        self.client.force_login(almacen)
        self.assertEqual(post("legalizar", {"firma": trazo}).status_code, 400)
        self.assertEqual(post("legalizar", {"firma": trazo, "nombre": "Almacén", "cargo": "Auxiliar",
                                           "documento": "30303", "cliente": "Otro"}).status_code, 302)
        acta.refresh_from_db()
        self.assertEqual(acta.estado, "Legalizada")
        self.assertEqual(acta.datos, original)
        self.assertEqual(post("legalizar", {"firma": trazo}).status_code, 400)
        respuesta = self.client.get(pdf)
        paginas = PdfReader(BytesIO(b"".join(respuesta.streaming_content))).pages
        texto = "\n".join(p.extract_text() for p in paginas)
        self.assertTrue(any(p.images for p in paginas))
        for etiqueta in ("Entrega", "Recepción", "Legalización"):
            self.assertIn(etiqueta, texto)
        self.assertIn("SN1", texto)
        self.assertIn("INV1", texto)
        self.assertIn("30303", texto)
