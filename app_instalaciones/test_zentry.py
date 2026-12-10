from datetime import date
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from app_instalaciones.models import AtencionZentry, DiaNoLaboralTecnico, NovedadZentry, Tecnico


class ZentryTests(TestCase):
    def test_guarda_ajustes_en_lote_sin_guardados_parciales(self):
        from app_instalaciones.models import TiempoManualZentry

        self.client.force_login(User.objects.create_superuser("lote_zentry"))
        tecnico = Tecnico.objects.create(nombre="Técnico del lote")
        url = reverse("dashboard_instalaciones") + "?seccion=mantenimientos&fuente=zentry&mes_zentry=2026-09"
        datos = {"accion": "tiempo_manual_lote", "fecha": ["2026-09-01", "2026-09-02"],
                 "tecnico": [tecnico.pk, tecnico.pk], "tiempo": ["1:00", "2:30"]}
        self.client.post(url, dict(datos, nota=["Orden física", ""]))
        self.assertFalse(TiempoManualZentry.objects.exists())
        self.client.post(url, dict(datos, nota=["Orden física", "Visita sin celular"]))
        self.assertEqual(TiempoManualZentry.objects.count(), 2)

    def test_jornada_cambia_desde_su_vigencia(self):
        from app_instalaciones.home_views.zentry import calcular_periodo

        self.client.force_login(User.objects.create_superuser("vigencia_zentry"))
        url = reverse("configuracion_horarios_tecnicos")
        self.assertEqual(self.client.post(url, {
            "accion": "guardar_horarios", "vigente_desde": "2026-09-02",
            "vigente_hasta": "2026-09-02",
            "BASE_2_entrada_1": "08:00", "BASE_2_salida_1": "12:00", "BASE_2_activo": "1",
        }).status_code, 302)
        antes = calcular_periodo(date(2026, 9, 1), date(2026, 9, 1))
        mixto = calcular_periodo(date(2026, 9, 1), date(2026, 9, 2))
        self.assertEqual(antes[3], 7.5 * 3600)
        self.assertEqual(mixto[3], 11.5 * 3600)
        self.assertEqual(calcular_periodo(date(2026, 9, 3), date(2026, 9, 3))[3], 0)

    def test_guarda_varios_festivos_con_el_mismo_nombre(self):
        self.client.force_login(User.objects.create_superuser("festivos_zentry"))
        url = reverse("configuracion_horarios_tecnicos")
        respuesta = self.client.post(url, {
            "accion": "agregar_festivo", "fecha": ["2026-12-24", "2026-12-26"],
            "nombre": "Cierre operativo",
        }, follow=True)
        self.assertContains(respuesta, "Días no laborables guardados: 2.")
        self.assertEqual(list(DiaNoLaboralTecnico.objects.filter(
            nombre="CIERRE OPERATIVO",
        ).order_by("fecha").values_list("fecha", flat=True)), [date(2026, 12, 24), date(2026, 12, 26)])

    def test_agrega_y_elimina_tecnico_sin_historial(self):
        self.client.force_login(User.objects.create_superuser("catalogo_zentry"))
        url = reverse("configuracion_horarios_tecnicos")
        self.assertEqual(self.client.post(url, {"accion": "agregar_tecnico", "nombre_tecnico": "Técnico Nuevo"}).status_code, 302)
        tecnico = Tecnico.objects.get(nombre="TÉCNICO NUEVO")
        Tecnico.objects.create(nombre="DAVID CHAVEZ")
        Tecnico.objects.create(nombre="DAVID CHAVES", nombre_zentry_v1="DAVID CHAVEZ")
        self.client.post(url, {"accion": "guardar_equivalencias_zentry",
                               f"nombre_tecnico_{tecnico.pk}": "Técnico corregido",
                               f"nombre_zentry_v1_{tecnico.pk}": "NOMBRE EXCEL"})
        tecnico.refresh_from_db()
        self.assertEqual(tecnico.nombre, "TÉCNICO CORREGIDO")
        self.assertEqual(tecnico.nombre_zentry_v1, "NOMBRE EXCEL")
        datos = {"accion": "guardar_equivalencias_zentry", "eliminar_tecnico": tecnico.pk}
        novedad = NovedadZentry.objects.create(tecnico=tecnico, motivo="PERMISO", desde=date(2026, 9, 3), hasta=date(2026, 9, 3))
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        self.assertTrue(Tecnico.objects.filter(pk=tecnico.pk).exists())
        novedad.delete()
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        self.assertFalse(Tecnico.objects.filter(pk=tecnico.pk).exists())

    def test_importa_dos_formatos_y_excluye_dias(self):
        self.client.force_login(User.objects.create_superuser("zentry"))
        tecnico = Tecnico.objects.create(nombre="Técnico Zentry")
        config = reverse("configuracion_horarios_tecnicos")
        self.assertEqual(self.client.post(config, {
            "accion": "guardar_equivalencias_zentry",
            f"nombre_zentry_v1_{tecnico.pk}": "Operador Excel",
            f"nombre_zentry_v2_{tecnico.pk}": "Zentry, Técnico",
        }).status_code, 302)
        url = reverse("dashboard_instalaciones") + "?seccion=mantenimientos&fuente=zentry&mes_zentry=2026-09"

        def importar(version, encabezados, filas):
            libro = Workbook()
            libro.active.append(encabezados)
            for fila in filas:
                libro.active.append(fila)
            stream = BytesIO()
            libro.save(stream)
            return self.client.post(url, {
                "accion": version, "archivo": SimpleUploadedFile(f"{version}.xlsx", stream.getvalue()),
            })

        self.assertEqual(importar("v1", ["COD", "FECHA", "TECNICO", "INICIO", "FIN"], [
            ["A1", "2026-09-01", "Operador Excel", "08:00:00", "10:00:00"],
            ["A2", "2026-09-06", "Tecnico Zentry", "08:00:00", "10:00:00"],
        ]).status_code, 302)
        self.assertEqual(importar("v2", ["ID", "TECNICO", "Fecha inicial", "Fecha final"], [
            ["B1", "Zentry, Tecnico", "2 de sep de 2026, 08:00 a. m.", "2 de sep de 2026, 09:00 a. m."],
            ["B2", "Técnico Zentry", "3 de sep de 2026, 08:00 a. m.", "3 de sep de 2026, 09:00 a. m."],
        ]).status_code, 302)
        self.assertEqual(AtencionZentry.objects.count(), 4)
        DiaNoLaboralTecnico.objects.create(fecha=date(2026, 9, 2), nombre="Festivo de prueba")
        self.assertEqual(self.client.post(config, {
            "accion": "novedad", "tecnico": tecnico.pk, "motivo": "PERMISO",
            "desde": "2026-09-03", "hasta": "2026-09-03",
        }).status_code, 302)
        self.assertTrue(NovedadZentry.objects.filter(tecnico=tecnico, motivo="PERMISO").exists())
        respuesta = self.client.get(url)
        self.assertContains(respuesta, "Cumplimiento de actividades por técnico")
        _, celdas, real, esperado, porcentaje = respuesta.context["filas"][0]
        self.assertEqual([c[:2] for c in celdas[:3]], [("2:00:00", False), ("Festivo", True), ("Permiso", True)])
        self.assertEqual(real, "2:00:00")
        self.assertEqual(esperado, "168:00:00")
        self.assertGreater(porcentaje, 0)
        manual = {"accion": "tiempo_manual", "tecnico": tecnico.pk,
                  "fecha": "2026-09-01", "tiempo": "1:30", "nota": "Orden física"}
        self.assertEqual(self.client.post(url, manual).status_code, 302)
        respuesta = self.client.get(url)
        self.assertContains(respuesta, "Orden física")
        self.assertEqual(respuesta.context["filas"][0][2], "3:30:00")
        self.client.post(url, dict(manual, fecha="2026-09-03"))
        self.assertEqual(self.client.get(url).context["filas"][0][2], "3:30:00")
        self.assertEqual(importar("v1", ["COD", "FECHA", "TECNICO", "INICIO", "FIN"], [
            ["A1", "2026-09-01", "Operador Excel", "08:00:00", "20:00:00"],
        ]).status_code, 302)
        self.assertEqual(AtencionZentry.objects.count(), 4)
        respuesta = self.client.get(url)
        self.assertContains(respuesta, "1 actualizadas")
        self.assertContains(respuesta, "Supera el máximo de 12 horas")
        self.assertEqual(respuesta.context["filas"][0][2], "13:30:00")
        mensual = self.client.get(url + "&tendencia=meses")
        self.assertContains(mensual, "Tendencia mensual del equipo")
        self.assertContains(mensual, "Destacado: Técnico Zentry")
        self.assertAlmostEqual(mensual.context["puntos_tendencia"][0][1], mensual.context["promedio"])
        descarga = self.client.get(url + "&tendencia=meses&exportar=1")
        libro = load_workbook(BytesIO(b"".join(descarga.streaming_content)))
        self.assertEqual(libro.sheetnames, ["Cumplimiento", "Tendencia", "Detalle diario"])
        self.assertEqual(libro["Tendencia"]["A2"].value, "09/2026")
        self.assertEqual(len(libro["Cumplimiento"]._charts), 1)
        self.assertEqual(len(libro["Tendencia"]._charts), 1)
        self.client.post(config, {
            "accion": "novedad", "tecnico": tecnico.pk, "motivo": "DESVINCULACION",
            "desde": "2026-09-01",
        })
        fila = self.client.get(url).context["filas"][0]
        self.assertEqual(fila[2:4], ("13:30:00", "7:30:00"))
        self.assertEqual(fila[1][1][:2], ("Desvinculado", True))
        importar("v1", ["COD", "FECHA", "TECNICO", "INICIO", "FIN"], [
            ["POST-BAJA", "2026-10-01", "Operador Excel", "08:00:00", "10:00:00"],
        ])
        octubre = self.client.get(url.replace("2026-09", "2026-10"))
        self.assertEqual(octubre.context["filas"], [])
        NovedadZentry.objects.filter(tecnico=tecnico, motivo="DESVINCULACION").delete()
        self.client.post(config, {
            "accion": "novedad", "tecnico": tecnico.pk, "motivo": "VINCULACION",
            "desde": "2026-10-01",
        })
        self.assertEqual(self.client.get(url).context["filas"], [])
        self.assertEqual(self.client.get(url.replace("2026-09", "2026-10")).context["filas"][0][2], "2:00:00")
