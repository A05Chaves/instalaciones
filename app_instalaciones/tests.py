from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
import json
import shutil
import tempfile
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import Group, User
from django.conf import settings
from django.test import TestCase, override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from app_instalaciones.models import (
    Ciudad, CotizacionServicioTecnico, CuadroInsta, DiaNoLaboralTecnico, Ejecutivo,
    HistorialAsignacionMantenimiento,
    JornadaLaboralTecnico, Mantenimiento, NotificacionTecnico,
    RotacionTecnicoDisponible, Tecnico, ItemChecklistSmartCheck,
    ItemKitProyectoComercial, KitProyectoComercial,
    ProductoProyectoComercial, ProyectoSmartCheck, RegistroAuditoria,
    GestionComercial, VisitaComercialFonel,
)
from app_instalaciones.home_views.user_views import registrar_cambio_tecnico
from app_instalaciones.home_views.user_views import indicadores_ocupacion_tecnicos
from app_instalaciones.utils.importar_mantenimientos_pdf import (
    analizar_pdf_mantenimientos,
    extraer_mantenimiento_desde_texto,
    importar_resultados_pdf,
    preparar_resultados_para_session,
    restaurar_resultados_desde_session,
)
from app_instalaciones.utils.importar_mantenimientos_excel import analizar_excel_mantenimientos


class PerfilUsuarioTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user(
            username="usuario_perfil",
            password="Clave-actual-123",
            email="anterior@example.com",
        )
        self.client.force_login(self.usuario)

    def test_menu_enlaza_perfil_y_cambio_de_contrasena(self):
        respuesta = self.client.get(reverse("home"))

        self.assertContains(respuesta, reverse("mi_perfil"))
        self.assertContains(respuesta, reverse("cambiar_contrasena"))
        self.assertContains(respuesta, 'id="modo-oscuro-toggle"')

    def test_usuario_puede_actualizar_su_perfil(self):
        respuesta = self.client.post(reverse("mi_perfil"), {
            "username": "usuario_actualizado",
            "first_name": "Andrea",
            "last_name": "Trujillo",
            "email": "andrea@example.com",
        })

        self.assertRedirects(respuesta, reverse("mi_perfil"))
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.username, "usuario_actualizado")
        self.assertEqual(self.usuario.email, "andrea@example.com")

    def test_cambiar_contrasena_conserva_la_sesion(self):
        respuesta = self.client.post(reverse("cambiar_contrasena"), {
            "old_password": "Clave-actual-123",
            "new_password1": "Nueva-clave-segura-456",
            "new_password2": "Nueva-clave-segura-456",
        })

        self.assertRedirects(
            respuesta,
            reverse("cambiar_contrasena_completado"),
        )
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password("Nueva-clave-segura-456"))
        self.assertEqual(
            int(self.client.session["_auth_user_id"]),
            self.usuario.pk,
        )


class MatrizRolesTests(TestCase):
    def usuario_con_rol(self, username, rol):
        usuario = User.objects.create_user(username, password="Clave-12345")
        grupo, _ = Group.objects.get_or_create(name=rol)
        usuario.groups.add(grupo)
        return usuario

    def test_auditor_consulta_modulos_y_soportes_sin_editar(self):
        auditor = self.usuario_con_rol("auditor_prueba", "Auditor")
        mantenimiento = Mantenimiento.objects.create(
            codigo="AUD-1", cliente="Cliente", direccion="Calle 1"
        )
        cotizacion = CotizacionServicioTecnico.objects.create(
            codigo="AUD-1", registro="REG-AUD-1", cliente="Cliente",
            direccion="Calle 1", descripcion="Cotización auditoría",
            soporte_contenido=b"%PDF-1.4 soporte de prueba",
            soporte_nombre="soporte-auditor.pdf",
        )
        proyecto = ProyectoSmartCheck.objects.create(
            numero="PRO-AUD-1", nombre="Proyecto", cliente="Cliente",
            ciudad="Pasto", direccion="Calle 1", sistemas=["ALARMA"],
        )
        self.client.force_login(auditor)

        for nombre, args in [
            ("lista_instalaciones", []),
            ("listar_mantenimientos", []),
            ("dashboard_instalaciones", []),
            ("smartcheck_listar", []),
            ("smartcheck_visitas", []),
            ("smartcheck_detalle", [proyecto.pk]),
            ("listar_cotizaciones_tecnicas", []),
            ("descargar_soporte_cotizacion", [cotizacion.pk]),
        ]:
            self.assertEqual(self.client.get(reverse(nombre, args=args)).status_code, 200)

        self.assertEqual(
            self.client.post(reverse("mantenimiento_eliminar", args=[mantenimiento.pk])).status_code,
            302,
        )
        self.assertTrue(Mantenimiento.objects.filter(pk=mantenimiento.pk).exists())
        self.assertEqual(self.client.get(reverse("configuracion_usuarios")).status_code, 302)

    def test_almacen_anexa_observacion_y_no_reemplaza_historial(self):
        almacen = self.usuario_con_rol("almacen_prueba", "Almacen")
        Ciudad.objects.create(nombre="Pasto")
        instalacion = CuadroInsta.objects.create(
            pvg=99001, codigo="123", cliente="Cliente", ciudad="Pasto",
            direccion="Calle 1", observacion="NOTA ANTERIOR", en_bodega="NO",
        )
        self.client.force_login(almacen)

        respuesta = self.client.post(
            reverse("editar_instalacion", args=[instalacion.pk]),
            {"en_bodega": "SI", "observacion": "Nueva nota de bodega"},
        )

        self.assertEqual(
            respuesta.status_code,
            302,
            getattr(respuesta.context.get("form"), "errors", {}) if respuesta.context else {},
        )
        instalacion.refresh_from_db()
        self.assertEqual(instalacion.en_bodega, "SI")
        self.assertIn("NOTA ANTERIOR", instalacion.observacion)
        self.assertIn("Nueva nota de bodega", instalacion.observacion)

    def test_facturacion_solo_ve_indicadores_logisticos(self):
        facturacion = self.usuario_con_rol("facturacion_prueba", "Facturacion")
        self.client.force_login(facturacion)

        respuesta = self.client.get(
            reverse("dashboard_instalaciones"), {"seccion": "mantenimientos"}
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["seccion"], "almacen")
        self.assertNotContains(respuesta, "Mantenimientos</a>")


class EstadoFacturacionTests(TestCase):
    def crear_instalacion_alistada(self):
        return CuadroInsta.objects.create(
            pvg=1001,
            ciudad="Bogotá",
            estado="LEGALIZADO",
            orden="ORD-1",
            alistado=True,
            fecha_alistado=timezone.now().date() - timedelta(days=3),
        )

    def test_retenido_cierra_el_mismo_indicador(self):
        instalacion = self.crear_instalacion_alistada()
        instalacion.estado_facturacion = "RETENIDO"
        instalacion.save()

        self.assertFalse(instalacion.facturado)
        self.assertEqual(instalacion.fecha_facturacion, timezone.now().date())
        self.assertEqual(instalacion.dias_para_facturar, 3)
        self.assertTrue(instalacion.cerrado_total)

    def test_vista_permite_marcar_como_facturado(self):
        grupo = Group.objects.create(name="Facturacion")
        usuario = User.objects.create_user("facturacion", password="prueba123")
        usuario.groups.add(grupo)
        instalacion = self.crear_instalacion_alistada()
        self.client.force_login(usuario)

        response = self.client.post(
            reverse("facturar_instalacion", args=[instalacion.id]),
            {"estado_facturacion": "FACTURADO"},
        )

        self.assertEqual(response.status_code, 200, response.content)
        instalacion.refresh_from_db()
        self.assertEqual(instalacion.estado_facturacion, "FACTURADO")
        self.assertTrue(instalacion.facturado)
        self.assertEqual(instalacion.dias_para_facturar, 3)


class DashboardInstalacionesTests(TestCase):
    def setUp(self):
        grupo = Group.objects.create(name="Administrador")
        self.usuario = User.objects.create_user("administrador", password="prueba123")
        self.usuario.groups.add(grupo)
        self.client.force_login(self.usuario)

    def test_grupo_operativo_puede_ver_dashboard_y_mes_invalido_no_falla(self):
        response = self.client.get(reverse("dashboard_instalaciones"), {"mes": "invalido"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["mes"], "")

    def test_excluye_fechas_negativas_e_incluye_pendientes_vencidos(self):
        hoy = timezone.localdate()
        fecha_ingreso = timezone.make_aware(
            datetime.combine(hoy, time.min)
        )

        CuadroInsta.objects.create(
            pvg=2001,
            ciudad="Pasto",
            estado="LEGALIZADO",
            fecha=fecha_ingreso,
            fecha_inicio=hoy - timedelta(days=1),
        )
        CuadroInsta.objects.create(
            pvg=2002,
            ciudad="Pasto",
            estado="LEGALIZADO",
            fecha=fecha_ingreso - timedelta(days=5),
            fecha_inicio=hoy,
        )
        CuadroInsta.objects.create(
            pvg=2003,
            ciudad="Pasto",
            estado="LEGALIZADO",
            finaliza=hoy - timedelta(days=3),
        )
        CuadroInsta.objects.create(
            pvg=2004,
            ciudad="Pasto",
            estado="LEGALIZADO",
            alistado=True,
            fecha_alistado=hoy - timedelta(days=3),
        )

        response = self.client.get(reverse("dashboard_instalaciones"))

        self.assertEqual(response.context["inconsistencias_instalacion"], 1)
        self.assertEqual(response.context["total_instalacion"], 1)
        self.assertEqual(response.context["promedio_instalacion"], 5)
        self.assertEqual(response.context["vencidos_almacen"], 1)
        self.assertEqual(response.context["vencidos_facturacion"], 1)

    def test_detalles_almacen_y_facturacion_renderizan_campos_de_fecha(self):
        hoy = timezone.localdate()
        CuadroInsta.objects.create(
            pvg=2099,
            cliente="CLIENTE INDICADORES",
            ciudad="PASTO",
            estado="LEGALIZADO",
            finaliza=hoy - timedelta(days=4),
            alistado=True,
            fecha_alistado=hoy - timedelta(days=2),
            estado_facturacion="FACTURADO",
            facturado=True,
            fecha_facturacion=hoy,
        )

        almacen = self.client.get(
            reverse("dashboard_instalaciones"), {"seccion": "almacen"}
        )
        facturacion = self.client.get(
            reverse("dashboard_instalaciones"), {"seccion": "facturacion"}
        )

        self.assertEqual(almacen.status_code, 200)
        self.assertContains(almacen, "CLIENTE INDICADORES")
        self.assertContains(almacen, (hoy - timedelta(days=2)).isoformat())
        self.assertEqual(facturacion.status_code, 200)
        self.assertContains(facturacion, "CLIENTE INDICADORES")
        self.assertContains(facturacion, hoy.isoformat())


class ListaMantenimientosTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user("operador", password="prueba123")
        administradores, _ = Group.objects.get_or_create(name="Administrador")
        self.usuario.groups.add(administradores)
        self.client.force_login(self.usuario)
        Mantenimiento.objects.create(
            codigo="COD-001",
            cliente="Cliente Pasto",
            ciudad="Pasto",
            direccion="Calle 1",
        )
        Mantenimiento.objects.create(
            codigo="COD-002",
            cliente="Cliente Cali",
            ciudad="Cali",
            direccion="Calle 2",
        )

    def test_formulario_nuevo_esta_cerrado_por_defecto(self):
        response = self.client.get(reverse("listar_mantenimientos"))

        self.assertContains(response, 'id="panel-nuevo-mantenimiento" class="collapse"')

    def test_tabla_muestra_diez_mantenimientos_por_pagina(self):
        for numero in range(3, 13):
            Mantenimiento.objects.create(
                codigo=f"COD-{numero:03d}",
                cliente=f"Cliente {numero}",
                direccion=f"Calle {numero}",
            )

        primera = self.client.get(reverse("listar_mantenimientos"))
        segunda = self.client.get(
            reverse("listar_mantenimientos"),
            {"pagina": 2},
        )

        self.assertEqual(len(primera.context["pagina_mantenimientos"]), 10)
        self.assertEqual(len(segunda.context["pagina_mantenimientos"]), 2)
        self.assertEqual(primera.context["total_mantenimientos"], 12)
        self.assertContains(primera, "Siguiente")

    def test_filtra_mantenimientos_por_texto(self):
        response = self.client.get(
            reverse("listar_mantenimientos"),
            {"busqueda": "Pasto"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["mantenimientos"]), 1)
        self.assertContains(response, "Cliente Pasto")
        self.assertNotContains(response, "Cliente Cali")

    def test_actividad_autenticada_renueva_la_sesion(self):
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)

        response = self.client.post(reverse("renovar_sesion"))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertGreater(response.json()["vence_en_segundos"], 0)

    def test_ordena_por_fecha_del_servicio_del_mas_nuevo_al_mas_antiguo(self):
        zona = timezone.get_current_timezone()
        Mantenimiento.objects.filter(codigo="COD-001").update(
            fecha_creacion_servicio=timezone.make_aware(
                datetime(2026, 7, 6, 8, 0), zona
            )
        )
        Mantenimiento.objects.filter(codigo="COD-002").update(
            fecha_creacion_servicio=timezone.make_aware(
                datetime(2026, 7, 20, 8, 0), zona
            )
        )

        response = self.client.get(reverse("listar_mantenimientos"))
        codigos = list(response.context["mantenimientos"].values_list(
            "codigo", flat=True
        ))

        self.assertEqual(codigos, ["COD-002", "COD-001"])

    def test_permite_ordenar_columnas_ascendente_y_descendente(self):
        ascendente = self.client.get(
            reverse("listar_mantenimientos"),
            {"orden": "cliente", "direccion_orden": "asc"},
        )
        descendente = self.client.get(
            reverse("listar_mantenimientos"),
            {"orden": "cliente", "direccion_orden": "desc"},
        )

        clientes_asc = list(
            ascendente.context["mantenimientos"].values_list("cliente", flat=True)
        )
        clientes_desc = list(
            descendente.context["mantenimientos"].values_list("cliente", flat=True)
        )
        self.assertEqual(clientes_asc, ["Cliente Cali", "Cliente Pasto"])
        self.assertEqual(clientes_desc, ["Cliente Pasto", "Cliente Cali"])
        self.assertContains(ascendente, "Ordenar por Cliente")
        self.assertContains(ascendente, "fa-sort-up")

    def test_ordenamiento_conserva_los_filtros(self):
        response = self.client.get(
            reverse("listar_mantenimientos"),
            {
                "busqueda": "Cliente",
                "fecha_desde": "2026-01-01",
                "orden": "codigo",
                "direccion_orden": "asc",
            },
        )

        self.assertContains(response, "busqueda=Cliente")
        self.assertContains(response, "fecha_desde=2026-01-01")

    def test_filtra_por_fecha_efectiva_del_mantenimiento(self):
        zona = timezone.get_current_timezone()
        Mantenimiento.objects.filter(codigo="COD-001").update(
            fecha_creacion_servicio=timezone.make_aware(
                datetime(2026, 7, 6, 8, 0), zona
            )
        )
        Mantenimiento.objects.filter(codigo="COD-002").update(
            fecha_creacion_servicio=timezone.make_aware(
                datetime(2026, 7, 20, 8, 0), zona
            )
        )

        response = self.client.get(
            reverse("listar_mantenimientos"), {"fecha": "2026-07-20"}
        )

        codigos = list(response.context["mantenimientos"].values_list(
            "codigo", flat=True
        ))
        self.assertEqual(codigos, ["COD-002"])

    def test_filtra_mantenimientos_por_intervalo_de_fechas(self):
        zona = timezone.get_current_timezone()
        Mantenimiento.objects.filter(codigo="COD-001").update(
            fecha_creacion_servicio=timezone.make_aware(
                datetime(2026, 7, 6, 8, 0), zona
            )
        )
        Mantenimiento.objects.filter(codigo="COD-002").update(
            fecha_creacion_servicio=timezone.make_aware(
                datetime(2026, 7, 20, 8, 0), zona
            )
        )
        Mantenimiento.objects.create(
            codigo="COD-003",
            cliente="Cliente intermedio",
            direccion="Calle 3",
            fecha_creacion_servicio=timezone.make_aware(
                datetime(2026, 7, 12, 8, 0), zona
            ),
        )

        response = self.client.get(reverse("listar_mantenimientos"), {
            "fecha_desde": "2026-07-18",
            "fecha_hasta": "2026-07-10",
        })

        codigos = list(response.context["mantenimientos"].values_list(
            "codigo", flat=True
        ))
        self.assertEqual(codigos, ["COD-003"])
        self.assertEqual(response.context["fecha_desde_filtro"], "2026-07-10")
        self.assertEqual(response.context["fecha_hasta_filtro"], "2026-07-18")

    def test_filtra_por_estado_movil_asignado(self):
        tecnico = Tecnico.objects.create(nombre="Técnico filtro")
        Mantenimiento.objects.filter(codigo="COD-002").update(tecnico=tecnico)

        response = self.client.get(
            reverse("listar_mantenimientos"), {"estado_movil": "ASIGNADO"}
        )

        codigos = list(response.context["mantenimientos"].values_list(
            "codigo", flat=True
        ))
        self.assertEqual(codigos, ["COD-002"])

    def test_orden_registrada_por_operador_marca_el_servicio_realizado(self):
        mantenimiento = Mantenimiento.objects.get(codigo="COD-001")
        mantenimiento.orden = "OT-123"
        mantenimiento.realizado = timezone.localdate()
        mantenimiento.hora_entrada = time(8, 0)
        mantenimiento.hora_salida = time(9, 0)
        mantenimiento.novedad = "Servicio realizado desde plataforma"
        mantenimiento.save()
        mantenimiento.refresh_from_db()

        self.assertEqual(mantenimiento.estado_operativo, "FINALIZADO")
        self.assertEqual(mantenimiento.get_estado_operativo_display(), "Realizado")

    def test_asignar_tecnico_no_cierra_el_servicio(self):
        mantenimiento = Mantenimiento.objects.get(codigo="COD-001")
        tecnico = Tecnico.objects.create(nombre="Técnico asignado")
        mantenimiento.tecnico = tecnico
        mantenimiento.realizado = timezone.localdate()
        mantenimiento.save()
        mantenimiento.refresh_from_db()

        self.assertEqual(mantenimiento.estado_operativo, "PENDIENTE")

        response = self.client.get(reverse("listar_mantenimientos"))
        self.assertContains(response, "Asignado")

    def test_edicion_parcial_no_registra_none_como_orden(self):
        mantenimiento = Mantenimiento.objects.get(codigo="COD-001")

        response = self.client.post(
            reverse("mantenimiento_actualizar", args=[mantenimiento.pk]),
            {
                "cliente": "Cliente corregido",
                "orden": "None",
            },
        )

        self.assertEqual(response.status_code, 200, response.content)
        mantenimiento.refresh_from_db()
        self.assertEqual(mantenimiento.cliente, "Cliente corregido")
        self.assertFalse(mantenimiento.orden)
        self.assertIsNone(mantenimiento.fecha_orden)
        self.assertEqual(mantenimiento.estado_operativo, "PENDIENTE")

    def test_asignar_tecnico_con_fila_completa_ignora_orden_none_y_notifica(self):
        mantenimiento = Mantenimiento.objects.get(codigo="COD-001")
        tecnico = Tecnico.objects.create(nombre="Técnico notificado")
        Mantenimiento.objects.filter(pk=mantenimiento.pk).update(
            orden="None",
            fecha_orden=timezone.now(),
        )
        mantenimiento.refresh_from_db()

        response = self.client.post(
            reverse("mantenimiento_actualizar", args=[mantenimiento.pk]),
            {
                "codigo": mantenimiento.codigo,
                "cliente": mantenimiento.cliente,
                "ciudad": mantenimiento.ciudad,
                "direccion": mantenimiento.direccion,
                "tipo_servicio": mantenimiento.tipo_servicio,
                "tipo_falla": mantenimiento.tipo_falla or "",
                "observacion": mantenimiento.observacion or "",
                "novedad": mantenimiento.novedad or "",
                "tecnico": str(tecnico.pk),
                "fecha_programada": "",
                "hora_entrada": "",
                "hora_salida": "",
                "orden": "None",
                "realizado": "",
            },
        )

        self.assertEqual(response.status_code, 200, response.content)
        mantenimiento.refresh_from_db()
        self.assertEqual(mantenimiento.tecnico, tecnico)
        self.assertFalse(mantenimiento.orden)
        self.assertIsNone(mantenimiento.fecha_orden)
        self.assertEqual(mantenimiento.estado_operativo, "PENDIENTE")
        self.assertTrue(NotificacionTecnico.objects.filter(
            tecnico=tecnico,
            mantenimiento=mantenimiento,
            tipo="ASIGNACION",
        ).exists())

    def test_orden_vacia_no_se_renderiza_como_none(self):
        response = self.client.get(reverse("listar_mantenimientos"))

        self.assertNotContains(response, 'name="orden"\n                                   value="None"')

    def test_no_permite_estado_en_proceso_sin_tecnico(self):
        mantenimiento = Mantenimiento.objects.get(codigo="COD-001")
        Ciudad.objects.get_or_create(nombre=mantenimiento.ciudad)
        superusuario = User.objects.create_superuser(
            "super_sin_tecnico", "super2@example.com", "Clave-12345"
        )
        self.client.force_login(superusuario)
        response = self.client.post(
            reverse("mantenimiento_actualizar", args=[mantenimiento.pk]),
            {
                "codigo": mantenimiento.codigo,
                "cliente": mantenimiento.cliente,
                "direccion": mantenimiento.direccion,
                "tipo_servicio": mantenimiento.tipo_servicio,
                "tipo_falla": "F.COMUNICACION",
                "tecnico": "",
                "estado_operativo": "EN_PROCESO",
            },
        )
        self.assertEqual(response.status_code, 400)
        respuesta = response.json()
        self.assertIn("error", respuesta, respuesta)
        self.assertIn("sin asignar un técnico", respuesta["error"])
        mantenimiento.refresh_from_db()
        self.assertEqual(mantenimiento.estado_operativo, "PENDIENTE")
        self.assertIsNone(mantenimiento.tecnico)

    def test_superadministrador_puede_editar_completo_un_servicio_cerrado(self):
        Ciudad.objects.get_or_create(nombre="Pasto")
        mantenimiento = Mantenimiento.objects.get(codigo="COD-001")
        mantenimiento.orden = "OT-CERRADA"
        mantenimiento.realizado = timezone.localdate()
        mantenimiento.hora_entrada = time(8, 0)
        mantenimiento.hora_salida = time(9, 0)
        mantenimiento.novedad = "Trabajo terminado"
        mantenimiento.save()

        superusuario = User.objects.create_superuser(
            "super_mantenimiento", "super@example.com", "Clave-12345"
        )
        self.client.force_login(superusuario)
        response = self.client.post(
            reverse("mantenimiento_actualizar", args=[mantenimiento.pk]),
            {
                "codigo": "COD-SUPER",
                "cliente": "Cliente corregido",
                "tipo_falla": "OTRO",
                "realizado": "2026-07-28",
                "hora_entrada": "10:15:00",
                "hora_salida": "11:40:00",
                "estado_operativo": "PENDIENTE",
            },
        )

        self.assertEqual(response.status_code, 200, response.content)
        mantenimiento.refresh_from_db()
        self.assertEqual(mantenimiento.codigo, "COD-SUPER")
        self.assertEqual(mantenimiento.cliente, "Cliente corregido")
        self.assertEqual(mantenimiento.estado_operativo, "PENDIENTE")
        self.assertEqual(
            timezone.localtime(mantenimiento.inicio_tecnico).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            "2026-07-28 10:15:00",
        )
        self.assertEqual(
            timezone.localtime(mantenimiento.fin_tecnico).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            "2026-07-28 11:40:00",
        )
        self.assertEqual(mantenimiento.duracion_servicio, "01:25:00")
        tabla = self.client.get(reverse("listar_mantenimientos"))
        self.assertContains(tabla, "10:15:00")
        self.assertContains(tabla, "11:40:00")


class PermisosMantenimientosTests(TestCase):
    def test_roles_operativos_no_pueden_abrir_mantenimientos(self):
        for nombre_rol in ("Almacen", "Programador", "Facturacion"):
            with self.subTest(rol=nombre_rol):
                usuario = User.objects.create_user(
                    f"usuario_{nombre_rol.lower()}", password="prueba123"
                )
                grupo, _ = Group.objects.get_or_create(name=nombre_rol)
                usuario.groups.add(grupo)
                self.client.force_login(usuario)

                response = self.client.get(reverse("listar_mantenimientos"))

                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("home")))

    def test_administrador_puede_abrir_mantenimientos(self):
        usuario = User.objects.create_user("admin_mantenimientos", password="prueba123")
        grupo, _ = Group.objects.get_or_create(name="Administrador")
        usuario.groups.add(grupo)
        self.client.force_login(usuario)

        response = self.client.get(reverse("listar_mantenimientos"))

        self.assertEqual(response.status_code, 200)

    def test_coordinador_opera_ambos_modulos_sin_acceso_administrativo(self):
        usuario = User.objects.create_user("coordinador", password="prueba123")
        grupo, _ = Group.objects.get_or_create(name="Coordinador")
        usuario.groups.add(grupo)
        self.client.force_login(usuario)

        mantenimiento = Mantenimiento.objects.create(
            codigo="COORD-1", cliente="Cliente", direccion="Calle 1"
        )

        self.assertEqual(
            self.client.get(reverse("listar_mantenimientos")).status_code, 200
        )
        self.assertEqual(
            self.client.get(reverse("registro_inst")).status_code, 200
        )
        self.assertEqual(
            self.client.get(reverse("configuracion_usuarios")).status_code, 302
        )
        self.assertEqual(self.client.get("/admin/").status_code, 302)

        response = self.client.post(
            reverse("mantenimiento_eliminar", args=[mantenimiento.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Mantenimiento.objects.filter(pk=mantenimiento.pk).exists())


class ConfiguracionUsuariosTests(TestCase):
    def test_superusuario_crea_tecnico_sin_acceso_a_admin_django(self):
        administrador = User.objects.create_superuser(
            "superconfig", "super@example.com", "ClaveSegura-4567"
        )
        tecnico = Tecnico.objects.create(nombre="Técnico creado")
        grupo = Group.objects.create(name="Tecnico")
        self.client.force_login(administrador)

        response = self.client.post(reverse("configuracion_usuarios"), {
            "accion": "crear_usuario",
            "username": "nuevo_tecnico",
            "first_name": "Nuevo",
            "last_name": "Técnico",
            "email": "tecnico@example.com",
            "password1": "ClaveTecnico-9876",
            "password2": "ClaveTecnico-9876",
            "grupo_id": grupo.pk,
            "tecnico_id": tecnico.pk,
        })

        self.assertRedirects(response, reverse("configuracion_usuarios"))
        usuario = User.objects.get(username="nuevo_tecnico")
        tecnico.refresh_from_db()
        self.assertEqual(tecnico.usuario, usuario)
        self.assertTrue(usuario.groups.filter(name="Tecnico").exists())
        self.assertFalse(usuario.is_staff)
        self.assertFalse(usuario.is_superuser)

    def test_usuario_puede_ser_administrador_y_tecnico_a_la_vez(self):
        superusuario = User.objects.create_superuser(
            "super_roles", "roles@example.com", "ClaveSegura-4567"
        )
        tecnico = Tecnico.objects.create(nombre="Técnico administrador")
        administrador = Group.objects.create(name="Administrador")
        rol_tecnico = Group.objects.create(name="Tecnico")
        self.client.force_login(superusuario)

        response = self.client.post(reverse("configuracion_usuarios"), {
            "accion": "crear_usuario",
            "username": "admin_tecnico",
            "first_name": "Administrador",
            "last_name": "Técnico",
            "password1": "ClaveTecnico-9876",
            "password2": "ClaveTecnico-9876",
            "grupo_ids": [administrador.pk, rol_tecnico.pk],
            "tecnico_id": tecnico.pk,
        })

        self.assertRedirects(response, reverse("configuracion_usuarios"))
        usuario = User.objects.get(username="admin_tecnico")
        self.assertSetEqual(
            set(usuario.groups.values_list("name", flat=True)),
            {"Administrador", "Tecnico"},
        )
        self.assertEqual(usuario.perfil_tecnico, tecnico)

        self.client.logout()
        ingreso = self.client.post(reverse("login"), {
            "username": "admin_tecnico",
            "password": "ClaveTecnico-9876",
        })
        self.assertRedirects(ingreso, reverse("home"))
        inicio = self.client.get(reverse("home"))
        self.assertContains(inicio, "Administrador")
        self.assertContains(inicio, "Tecnico")
        self.assertContains(inicio, "Mis servicios")
        self.assertEqual(self.client.get(reverse("portal_tecnico")).status_code, 200)


class PortalTecnicoTests(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp(
            prefix="sesur-tests-media-", dir=settings.BASE_DIR
        )
        self.media_override = override_settings(MEDIA_ROOT=self.media_root)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.addCleanup(shutil.rmtree, self.media_root, True)
        self.usuario = User.objects.create_user("tecnico_movil", password="prueba123")
        self.otro_usuario = User.objects.create_user("otro_tecnico", password="prueba123")
        self.tecnico = Tecnico.objects.create(nombre="Técnico móvil", usuario=self.usuario)
        self.otro_tecnico = Tecnico.objects.create(nombre="Otro técnico", usuario=self.otro_usuario)
        self.servicio = Mantenimiento.objects.create(
            codigo="MOV-001", numero_ticket="REG-MOV-001",
            cliente="Cliente móvil", ciudad="Pasto",
            direccion="Calle móvil", tecnico=self.tecnico,
            fecha_programada=timezone.localdate(),
        )
        Mantenimiento.objects.create(
            codigo="AJENO-001", cliente="Servicio ajeno", ciudad="Cali",
            direccion="Calle ajena", tecnico=self.otro_tecnico,
            fecha_programada=timezone.localdate(),
        )
        self.client.force_login(self.usuario)

    def test_api_solo_entrega_servicios_del_tecnico_autenticado(self):
        response = self.client.get(reverse("api_servicios_tecnico"))

        self.assertEqual(response.status_code, 200)
        codigos = [item["codigo"] for item in response.json()["servicios"]]
        self.assertEqual(codigos, ["MOV-001"])

    def test_api_oculta_todos_los_servicios_realizados(self):
        ayer = timezone.localdate() - timedelta(days=1)
        Mantenimiento.objects.create(
            codigo="REALIZADO-AYER",
            cliente="Servicio anterior",
            direccion="Calle anterior",
            tecnico=self.tecnico,
            fecha_programada=timezone.localdate(),
            realizado=ayer,
            estado_operativo="FINALIZADO",
        )
        Mantenimiento.objects.create(
            codigo="REALIZADO-HOY",
            cliente="Servicio de hoy",
            direccion="Calle de hoy",
            tecnico=self.tecnico,
            fecha_programada=ayer,
            realizado=timezone.localdate(),
            estado_operativo="FINALIZADO",
        )

        response = self.client.get(reverse("api_servicios_tecnico"))
        codigos = [item["codigo"] for item in response.json()["servicios"]]

        self.assertNotIn("REALIZADO-HOY", codigos)
        self.assertNotIn("REALIZADO-AYER", codigos)

    def test_api_oculta_servicio_con_fecha_realizada_aunque_conserve_estado_pendiente(self):
        Mantenimiento.objects.create(
            codigo="REALIZADO-ESTADO-ANTIGUO",
            cliente="Servicio realizado",
            direccion="Calle realizada",
            tecnico=self.tecnico,
            fecha_programada=timezone.localdate(),
            realizado=timezone.localdate(),
            estado_operativo="PENDIENTE",
        )

        response = self.client.get(reverse("api_servicios_tecnico"))
        codigos = [item["codigo"] for item in response.json()["servicios"]]

        self.assertNotIn("REALIZADO-ESTADO-ANTIGUO", codigos)

    def test_portal_muestra_contador_superior_de_pendientes(self):
        response = self.client.get(reverse("portal_tecnico"))

        self.assertContains(response, 'id="total-pendientes"')
        self.assertContains(response, "Servicios asignados por realizar")
        self.assertContains(response, 'id="alerta-asignacion"')
        self.assertContains(response, "Activar alertas")

    def test_api_oculta_servicio_cerrado_con_orden_aunque_estado_siga_pendiente(self):
        self.servicio.orden = "OT-CERRADA"
        self.servicio.save(update_fields=["orden"])

        response = self.client.get(reverse("api_servicios_tecnico"))
        codigos = [item["codigo"] for item in response.json()["servicios"]]

        self.assertNotIn("MOV-001", codigos)

    def test_orden_cerrada_devuelve_instruccion_de_retirar_del_movil(self):
        self.servicio.orden = "OT-CERRADA"
        self.servicio.save(update_fields=["orden"])

        response = self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "EN_PROCESO", "novedad": ""}' % self.servicio.pk,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.json()["retirar"])

    def test_servicio_en_proceso_cerrado_no_bloquea_iniciar_otro(self):
        self.servicio.estado_operativo = "EN_PROCESO"
        self.servicio.orden = "OT-CERRADA"
        self.servicio.save(update_fields=["estado_operativo", "orden"])
        segundo = Mantenimiento.objects.create(
            codigo="MOV-LIBRE", cliente="Libre", direccion="Calle",
            tecnico=self.tecnico, fecha_programada=timezone.localdate(),
        )

        response = self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "EN_PROCESO", "novedad": ""}' % segundo.pk,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)

    def test_tecnico_puede_iniciar_servicio_asignado(self):
        response = self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "EN_PROCESO", "novedad": "En sitio"}' % self.servicio.pk,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.servicio.refresh_from_db()
        self.assertEqual(self.servicio.estado_operativo, "EN_PROCESO")
        self.assertIsNotNone(self.servicio.inicio_tecnico)
        self.assertEqual(self.servicio.novedad, "En sitio")
        self.assertIn("[NOTA TÉCNICO - Técnico móvil -", self.servicio.observacion)
        self.assertIn("En sitio", self.servicio.observacion)
        self.assertEqual(response.json()["servicio"]["codigo"], "MOV-001")

        self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "FINALIZADO", "novedad": "En sitio"}' % self.servicio.pk,
            content_type="application/json",
        )
        self.servicio.refresh_from_db()
        self.assertEqual(self.servicio.observacion.count("[NOTA TÉCNICO"), 1)
        self.assertEqual(self.servicio.realizado, timezone.localdate())

    def test_finalizado_solo_admite_orden_y_luego_queda_bloqueado(self):
        Ciudad.objects.create(nombre="Pasto")
        self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "EN_PROCESO", "novedad": ""}' % self.servicio.pk,
            content_type="application/json",
        )
        self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "FINALIZADO", "novedad": "Terminado"}' % self.servicio.pk,
            content_type="application/json",
        )
        administrador = User.objects.create_user("operador_orden", password="prueba123")
        grupo = Group.objects.create(name="Administrador")
        administrador.groups.add(grupo)
        self.client.force_login(administrador)

        response = self.client.post(
            reverse("mantenimiento_actualizar", args=[self.servicio.pk]),
            {
                "orden": "OT-987",
                "realizado": "2026-07-27",
                "hora_entrada": "08:10:00",
                "hora_salida": "09:25:00",
                "novedad": "Se reemplazó el sensor y quedó funcionando.",
                "cliente": "Nombre no permitido",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.servicio.refresh_from_db()
        self.assertEqual(self.servicio.orden, "OT-987")
        self.assertEqual(self.servicio.cliente, "Cliente móvil")
        self.assertIsNotNone(self.servicio.fecha_orden)
        self.assertEqual(self.servicio.hora_entrada.strftime("%H:%M:%S"), "08:10:00")
        self.assertEqual(self.servicio.hora_salida.strftime("%H:%M:%S"), "09:25:00")
        self.assertEqual(self.servicio.duracion_servicio, "01:15:00")
        self.assertEqual(self.servicio.realizado.isoformat(), "2026-07-27")
        self.assertEqual(
            self.servicio.novedad,
            "Se reemplazó el sensor y quedó funcionando.",
        )
        self.assertIn("[NOTA OPERADOR - operador_orden -", self.servicio.observacion)
        self.assertIn("Se reemplazó el sensor", self.servicio.observacion)
        self.assertTrue(
            self.servicio.observacion.startswith(
                "[NOTA OPERADOR - operador_orden -"
            )
        )

        segundo_cambio = self.client.post(
            reverse("mantenimiento_actualizar", args=[self.servicio.pk]),
            {"orden": "OT-OTRA"},
        )
        self.assertEqual(segundo_cambio.status_code, 409)
        self.servicio.refresh_from_db()
        self.assertEqual(self.servicio.orden, "OT-987")

    def test_no_permite_dos_servicios_en_ejecucion(self):
        segundo = Mantenimiento.objects.create(
            codigo="MOV-002", cliente="Segundo", ciudad="Pasto",
            direccion="Calle 2", tecnico=self.tecnico,
            fecha_programada=timezone.localdate(),
        )
        primero = self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "EN_PROCESO", "novedad": ""}' % self.servicio.pk,
            content_type="application/json",
        )
        intento_segundo = self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "EN_PROCESO", "novedad": ""}' % segundo.pk,
            content_type="application/json",
        )

        self.assertEqual(primero.status_code, 200)
        self.assertEqual(intento_segundo.status_code, 409)
        self.assertIn("Tienes otro servicio abierto", intento_segundo.json()["error"])
        self.assertIn("finalizarlo o soltarlo", intento_segundo.json()["error"])
        segundo.refresh_from_db()
        self.assertEqual(segundo.estado_operativo, "PENDIENTE")

    def test_tecnico_puede_soltar_servicio_iniciado_por_error(self):
        inicio = self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "EN_PROCESO", "novedad": ""}' % self.servicio.pk,
            content_type="application/json",
        )
        soltar = self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "PENDIENTE", "novedad": ""}' % self.servicio.pk,
            content_type="application/json",
        )

        self.assertEqual(inicio.status_code, 200)
        self.assertEqual(soltar.status_code, 200)
        self.assertEqual(soltar.json()["servicio"]["inicio"], "")
        self.assertEqual(soltar.json()["servicio"]["fin"], "")
        self.servicio.refresh_from_db()
        self.assertEqual(self.servicio.estado_operativo, "PENDIENTE")
        self.assertIsNone(self.servicio.inicio_tecnico)
        self.assertIsNone(self.servicio.fin_tecnico)
        self.assertIsNone(self.servicio.hora_entrada)
        self.assertIsNone(self.servicio.hora_salida)
        self.assertIsNone(self.servicio.horas)
        self.assertIsNone(self.servicio.realizado)

        portal = self.client.get(reverse("portal_tecnico"))
        self.assertContains(portal, "Soltar servicio")
        self.assertContains(portal, "portal_tecnico.js?v=21")

    def test_alerta_servicio_en_ejecucion_despues_de_dos_horas(self):
        self.servicio.estado_operativo = "EN_PROCESO"
        self.servicio.inicio_tecnico = timezone.now() - timedelta(hours=2, minutes=5)
        self.servicio.save(update_fields=["estado_operativo", "inicio_tecnico"])

        respuesta = self.client.get(reverse("api_servicios_tecnico"))

        self.assertEqual(respuesta.status_code, 200)
        servicio = respuesta.json()["servicios"][0]
        self.assertTrue(servicio["alerta_cierre"])
        self.assertGreaterEqual(servicio["minutos_en_ejecucion"], 125)
        portal = self.client.get(reverse("portal_tecnico"))
        self.assertContains(portal, "Servicio pendiente de cierre")
        self.assertContains(portal, "Revisar y cerrar servicio")

    def test_tecnico_registra_cotizacion_con_descripcion_sin_pdf(self):
        response = self.client.post(
            reverse("registrar_cotizacion_tecnico", args=[self.servicio.pk]),
            {"descripcion": "Cambio de panel y dos sensores"},
        )

        self.assertEqual(response.status_code, 201, response.content)
        cotizacion = CotizacionServicioTecnico.objects.get(
            mantenimiento=self.servicio
        )
        self.assertEqual(cotizacion.codigo, "MOV-001")
        self.assertEqual(cotizacion.registro, "REG-MOV-001")
        self.assertEqual(cotizacion.cliente, "Cliente móvil")
        self.assertEqual(cotizacion.direccion, "Calle móvil")
        self.assertEqual(cotizacion.tecnico, self.tecnico)
        self.assertEqual(cotizacion.creado_por, self.usuario)
        self.assertIn("Cambio de panel", cotizacion.descripcion)
        self.assertFalse(cotizacion.soporte)
        self.assertIsNone(cotizacion.soporte_contenido)

        servicio = self.client.get(reverse("api_servicios_tecnico")).json()[
            "servicios"
        ][0]
        self.assertTrue(servicio["cotizacion_registrada"])

    def test_cotizacion_exige_descripcion_y_no_permite_duplicados(self):
        invalida = self.client.post(
            reverse("registrar_cotizacion_tecnico", args=[self.servicio.pk]),
            {"descripcion": ""},
        )
        self.assertEqual(invalida.status_code, 400)

        CotizacionServicioTecnico.objects.create(
            mantenimiento=self.servicio,
            tecnico=self.tecnico,
            codigo=self.servicio.codigo,
            cliente=self.servicio.cliente,
            direccion=self.servicio.direccion,
            descripcion="Cotización existente",
            soporte="cotizaciones_tecnicas/existente.pdf",
            creado_por=self.usuario,
        )
        repetida = self.client.post(
            reverse("registrar_cotizacion_tecnico", args=[self.servicio.pk]),
            {"descripcion": "Otra cotización"},
        )
        self.assertEqual(repetida.status_code, 409)

    def test_rol_cotizaciones_visualiza_la_cotizacion_en_el_nuevo_modulo(self):
        CotizacionServicioTecnico.objects.create(
            mantenimiento=self.servicio,
            tecnico=self.tecnico,
            codigo="MOV-001",
            registro="TKT-908",
            cliente="Cliente móvil",
            direccion="Calle móvil",
            descripcion="Cotizar panel de alarma",
            soporte="cotizaciones_tecnicas/soporte.pdf",
            creado_por=self.usuario,
        )
        usuario_cotizaciones = User.objects.create_user("usuario_cotizaciones")
        grupo, _ = Group.objects.get_or_create(name="Cotizaciones")
        usuario_cotizaciones.groups.add(grupo)
        self.client.force_login(usuario_cotizaciones)

        inicio = self.client.get(reverse("home"))
        listado = self.client.get(reverse("listar_cotizaciones_tecnicas"))

        self.assertContains(inicio, "Cotizaciones")
        self.assertEqual(listado.status_code, 200)
        self.assertContains(listado, "MOV-001")
        self.assertContains(listado, "TKT-908")
        self.assertContains(listado, "Cliente móvil")
        self.assertContains(listado, "Cotizar panel de alarma")

    def test_no_permite_soltar_servicio_que_no_esta_en_ejecucion(self):
        response = self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "PENDIENTE", "novedad": ""}' % self.servicio.pk,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 409)

    def test_finalizar_exige_novedad(self):
        self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "EN_PROCESO", "novedad": ""}' % self.servicio.pk,
            content_type="application/json",
        )

        response = self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "FINALIZADO", "novedad": ""}' % self.servicio.pk,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.servicio.refresh_from_db()
        self.assertEqual(self.servicio.estado_operativo, "EN_PROCESO")

    def test_asignacion_sin_fecha_se_programa_automaticamente(self):
        servicio = Mantenimiento.objects.create(
            codigo="SIN-FECHA", cliente="Sin fecha", direccion="Calle 3"
        )

        registrar_cambio_tecnico(servicio, None, self.tecnico, self.usuario)

        servicio.refresh_from_db()
        self.assertEqual(servicio.fecha_programada, timezone.localdate())

    def test_conserva_fecha_y_hora_reales_del_dispositivo(self):
        self.servicio.fecha_inicio = timezone.make_aware(
            datetime(2026, 7, 15, 15, 10)
        )
        self.servicio.fecha_fin = timezone.make_aware(
            datetime(2026, 7, 15, 15, 48)
        )
        self.servicio.horas = "0.63"
        self.servicio.save()

        inicio = self.client.post(
            reverse("api_servicios_tecnico"),
            data=(
                '{"id": %d, "estado": "EN_PROCESO", "novedad": "", '
                '"fecha_evento": "2026-07-24T14:15:00.000Z", "registrado_offline": true}'
            ) % self.servicio.pk,
            content_type="application/json",
        )
        fin = self.client.post(
            reverse("api_servicios_tecnico"),
            data=(
                '{"id": %d, "estado": "FINALIZADO", "novedad": "Trabajo terminado", '
                '"fecha_evento": "2026-07-24T14:15:35.000Z", "registrado_offline": true}'
            ) % self.servicio.pk,
            content_type="application/json",
        )

        self.assertEqual(inicio.status_code, 200)
        self.assertEqual(fin.status_code, 200)
        self.servicio.refresh_from_db()
        inicio_local = timezone.localtime(self.servicio.inicio_tecnico)
        fin_local = timezone.localtime(self.servicio.fin_tecnico)
        self.assertEqual((inicio_local.hour, inicio_local.minute), (9, 15))
        self.assertEqual((fin_local.hour, fin_local.minute, fin_local.second), (9, 15, 35))
        self.assertEqual(self.servicio.hora_entrada.strftime("%H:%M:%S"), "09:15:00")
        self.assertEqual(self.servicio.hora_salida.strftime("%H:%M:%S"), "09:15:35")
        self.assertEqual(str(self.servicio.horas), "0.01")
        self.assertEqual(self.servicio.duracion_servicio, "00:00:35")
        self.assertEqual(self.servicio.realizado.isoformat(), "2026-07-24")
        self.assertIn("2026-07-24 09:15", self.servicio.observacion)

    def test_tabla_administrativa_muestra_cambios_del_portal_movil(self):
        self.servicio.numero_ticket = "TICKET-MOV-001"
        self.servicio.save(update_fields=["numero_ticket"])
        self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "EN_PROCESO", "novedad": "En sitio"}' % self.servicio.pk,
            content_type="application/json",
        )
        administrador = User.objects.create_user("admin_tabla", password="prueba123")
        grupo = Group.objects.create(name="Administrador")
        administrador.groups.add(grupo)
        self.client.force_login(administrador)

        response = self.client.get(reverse("listar_mantenimientos"))

        self.assertContains(response, "Estado móvil")
        self.assertContains(response, "En proceso")
        self.assertContains(response, "En sitio")
        self.assertContains(response, "Ticket: TICKET-MOV-001")

    def test_tabla_administrativa_edita_ciudad_con_selector(self):
        Ciudad.objects.create(nombre="Pasto")
        Ciudad.objects.create(nombre="Cali")
        administrador = User.objects.create_superuser(
            "admin_ciudad_selector", "ciudades@example.com", "clave"
        )
        self.client.force_login(administrador)

        response = self.client.get(reverse("listar_mantenimientos"))

        self.assertContains(response, 'class="edit-mode form-select form-select-sm d-none" name="ciudad"')
        self.assertContains(response, '<option value="Cali">Cali</option>', html=True)

    def test_tecnico_no_puede_actualizar_servicio_ajeno(self):
        ajeno = Mantenimiento.objects.get(codigo="AJENO-001")
        response = self.client.post(
            reverse("api_servicios_tecnico"),
            data='{"id": %d, "estado": "FINALIZADO"}' % ajeno.pk,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 404)

    def test_reasignacion_avisa_al_tecnico_anterior_y_al_nuevo(self):
        registrar_cambio_tecnico(
            self.servicio, self.tecnico, self.otro_tecnico, self.usuario
        )

        self.assertEqual(HistorialAsignacionMantenimiento.objects.count(), 1)
        self.assertTrue(NotificacionTecnico.objects.filter(
            tecnico=self.tecnico, tipo="RETIRADO"
        ).exists())
        self.assertTrue(NotificacionTecnico.objects.filter(
            tecnico=self.otro_tecnico, tipo="REASIGNACION"
        ).exists())


class ImportacionMantenimientosPdfTests(TestCase):
    TEXTO_ASIGNADO = """
    Descripción Trabajo Abonado: 1823 Partición: 01 Nombre: CLIENTE PRUEBA
    Orden Nro. 64590 Dirección: Teléfono Celular:CALLE 1 2-3
    Asignado Estado: Etapa TecnicoREVISION GENERAL DE PANICOS
    FALLOS EQUIPOS ASIGNADO Creado por:
    """

    TEXTO_FINALIZADO = """
    Descripción Trabajo Abonado: 3419 Partición: 01 Nombre: CLIENTE FINAL
    Orden Nro. 64511 Dirección: Teléfono Celular:CALLE 17 13-56
    Finalizada Estado: Etapa TecnicoPROGRAMAR TIEMPO
    PROGRAMACION DATOS ACTA Fecha Inicio : 2026-07-0308:37:59
    Codigo Acta : 159-800 Tecnico : DIEGO COLIMBA MOTIVO VISITA
    Motivo visita: MANTENIMIENTO CORRECTIVO Mantenimiento correctivo: PROGRAMACION
    DATOS DEL CLIENTE Problema solucionado: SI DATOS COTIZACIÓN Cotizacion: NO
    Trabajo realizado: se configura el tiempo de entrada FIRMA CLIENTE
    MÁS DETALLES Fecha Fin : 2026-07-0308:59:51 PROGRAMACION FINALIZADA
    Creado: 2026-07-20 06:04:33
    Creado por:
    """

    def test_extrae_columnas_reales_y_fechas_sin_espacio(self):
        asignado = extraer_mantenimiento_desde_texto(self.TEXTO_ASIGNADO)
        finalizado = extraer_mantenimiento_desde_texto(self.TEXTO_FINALIZADO)

        self.assertEqual(asignado["estado_ticket"], "ASIGNADO")
        self.assertEqual(asignado["tipo_falla"], "FALLOS EQUIPOS")
        self.assertIn("REVISION GENERAL", asignado["pendiente"])
        self.assertEqual(finalizado["tecnico_nombre"], "DIEGO COLIMBA")
        self.assertEqual(finalizado["tipo_falla"], "PROGRAMACION")
        self.assertEqual(str(finalizado["horas"]), "0.36")
        self.assertEqual(
            finalizado["fecha_creacion_servicio"],
            datetime(2026, 7, 20, 6, 4, 33),
        )
        self.assertEqual(
            finalizado["observacion"],
            "se configura el tiempo de entrada",
        )

    def test_asocia_fecha_creado_de_pagina_continuacion_al_ticket_anterior(self):
        pagina_ticket = MagicMock()
        pagina_ticket.extract_text.return_value = self.TEXTO_ASIGNADO
        pagina_continuacion = MagicMock()
        pagina_continuacion.extract_text.return_value = """
            Creado por: RODRIGUEZ
            Creado: Tecnico: 2026-07-06 18:06:11
            Fecha Visita:
            Materiales:
        """

        with patch(
            "app_instalaciones.utils.importar_mantenimientos_pdf.PdfReader"
        ) as lector:
            lector.return_value.pages = [pagina_ticket, pagina_continuacion]
            resultados = analizar_pdf_mantenimientos(MagicMock())

        self.assertEqual(len(resultados), 1)
        self.assertEqual(
            resultados[0]["data"]["fecha_creacion_servicio"],
            datetime(2026, 7, 6, 18, 6, 11),
        )

    def test_extrae_fecha_cuando_pypdf_pone_el_valor_antes_de_creado(self):
        texto = """
            Creado por:
            Observación:
            RODRIGUEZ
            2026-07-06 18:06:11
            Creado:
            Fecha Visita:
            Tecnico:
            Materiales:
        """

        resultado = extraer_mantenimiento_desde_texto(texto)

        self.assertEqual(
            resultado["fecha_creacion_servicio"],
            datetime(2026, 7, 6, 18, 6, 11),
        )

    def test_no_actualiza_ticket_cerrado_con_orden_manual(self):
        usuario = User.objects.create_user("importador", password="prueba123")
        mantenimiento = Mantenimiento.objects.create(
            numero_ticket="64590",
            codigo="ANTERIOR",
            cliente="Anterior",
            direccion="Anterior",
            orden="ORDEN-MANUAL",
        )
        data = extraer_mantenimiento_desde_texto(self.TEXTO_ASIGNADO)
        data.update({"ciudad": "Pasto", "tecnico_id": None})

        resumen = importar_resultados_pdf(
            [{"data": data}],
            usuario,
            actualizar_existentes=True,
        )

        mantenimiento.refresh_from_db()
        self.assertEqual(resumen["actualizados"], 0)
        self.assertEqual(resumen["repetidos"], 1)
        self.assertEqual(mantenimiento.codigo, "ANTERIOR")
        self.assertFalse(mantenimiento.estado_ticket)
        self.assertEqual(mantenimiento.orden, "ORDEN-MANUAL")

    def test_actualizacion_solo_completa_vacios_y_conserva_tecnico_asignado(self):
        usuario = User.objects.create_user("importador_parcial", password="prueba123")
        tecnico = Tecnico.objects.create(nombre="TECNICO ASIGNADO")
        mantenimiento = Mantenimiento.objects.create(
            numero_ticket="64511",
            codigo="CODIGO CONSERVADO",
            cliente="CLIENTE CONSERVADO",
            direccion="",
            tecnico=tecnico,
            codigo_acta="159-800",
            orden="159-800",
        )
        data = extraer_mantenimiento_desde_texto(self.TEXTO_FINALIZADO)
        data.update({"ciudad": "Pasto", "tecnico_id": None})

        resumen = importar_resultados_pdf(
            [{"data": data}], usuario, actualizar_existentes=True
        )

        mantenimiento.refresh_from_db()
        self.assertEqual(resumen["actualizados"], 1)
        self.assertEqual(mantenimiento.tecnico, tecnico)
        self.assertEqual(mantenimiento.codigo, "CODIGO CONSERVADO")
        self.assertEqual(mantenimiento.cliente, "CLIENTE CONSERVADO")
        self.assertEqual(mantenimiento.direccion, "CALLE 17 13-56")
        self.assertEqual(mantenimiento.ciudad, "Pasto")

    def test_misma_acta_no_duplica_y_si_esta_completa_no_guarda_cambios(self):
        usuario = User.objects.create_user("importador_completo", password="prueba123")
        data = extraer_mantenimiento_desde_texto(self.TEXTO_FINALIZADO)
        data.update({"ciudad": "Pasto", "tecnico_id": None})
        primer_resumen = importar_resultados_pdf([{"data": data}], usuario)

        data_repetida = dict(data)
        data_repetida["numero_ticket"] = "TICKET-DIFERENTE"
        segundo_resumen = importar_resultados_pdf(
            [{"data": data_repetida}], usuario, actualizar_existentes=True
        )

        self.assertEqual(primer_resumen["creados"], 1)
        self.assertEqual(segundo_resumen["actualizados"], 0)
        self.assertEqual(segundo_resumen["repetidos"], 1)
        self.assertEqual(Mantenimiento.objects.count(), 1)
        self.assertEqual(
            Mantenimiento.objects.get().numero_ticket,
            "64511",
        )

    def test_muestra_duracion_importada_en_formato_horas_y_minutos(self):
        data = extraer_mantenimiento_desde_texto(self.TEXTO_FINALIZADO)
        mantenimiento = Mantenimiento(
            fecha_inicio=data["fecha_inicio"],
            fecha_fin=data["fecha_fin"],
            horas=data["horas"],
        )

        self.assertEqual(mantenimiento.duracion_servicio, "00:21:52")

    def test_codigo_acta_se_guarda_como_numero_de_orden(self):
        usuario = User.objects.create_user("importador_acta", password="prueba123")
        data = extraer_mantenimiento_desde_texto(self.TEXTO_FINALIZADO)
        data.update({"ciudad": "Pasto", "tecnico_id": None})

        resumen = importar_resultados_pdf([{"data": data}], usuario)

        mantenimiento = Mantenimiento.objects.get(numero_ticket="64511")
        self.assertEqual(resumen["creados"], 1)
        self.assertEqual(mantenimiento.codigo_acta, "159-800")
        self.assertEqual(mantenimiento.orden, "159-800")

    def test_muestra_duracion_manual_y_deja_vacio_si_no_hay_tiempos(self):
        mantenimiento = Mantenimiento(
            hora_entrada=time(8, 15),
            hora_salida=time(9, 45),
        )
        sin_tiempos = Mantenimiento()

        self.assertEqual(mantenimiento.duracion_servicio, "01:30:00")
        self.assertEqual(sin_tiempos.duracion_servicio, "")

    def test_restauracion_convierte_fechas_pdf_a_zona_horaria(self):
        data = extraer_mantenimiento_desde_texto(self.TEXTO_FINALIZADO)
        resultados = preparar_resultados_para_session([{"data": data}])

        restaurados = restaurar_resultados_desde_session(resultados)

        self.assertTrue(timezone.is_aware(restaurados[0]["data"]["fecha_inicio"]))
        self.assertTrue(timezone.is_aware(restaurados[0]["data"]["fecha_fin"]))

    def test_importacion_recorta_textos_al_limite_de_postgresql(self):
        usuario = User.objects.create_user("importador_largo", password="prueba123")
        data = extraer_mantenimiento_desde_texto(self.TEXTO_ASIGNADO)
        data.update({
            "numero_ticket": "LARGO-1",
            "codigo": "C" * 80,
            "cliente": "Cliente " * 30,
            "direccion": "Dirección " * 30,
            "omt": "O" * 180,
            "tecnico_nombre": "T" * 140,
            "tecnico_id": None,
            "ciudad": "Pasto",
        })

        resumen = importar_resultados_pdf([{"data": data}], usuario)

        mantenimiento = Mantenimiento.objects.get(numero_ticket="LARGO-1")
        self.assertEqual(resumen["creados"], 1)
        self.assertEqual(len(mantenimiento.codigo), 50)
        self.assertEqual(len(mantenimiento.cliente), 100)
        self.assertEqual(len(mantenimiento.direccion), 100)
        self.assertEqual(len(mantenimiento.omt), 100)
        self.assertEqual(len(mantenimiento.tecnico.nombre), 100)
        self.assertIsNotNone(mantenimiento.fecha_creacion_servicio)
        self.assertEqual(
            timezone.localtime(mantenimiento.fecha_creacion_servicio).date(),
            timezone.localdate(),
        )


class IndicadoresAtencionMantenimientosTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_superuser(
            "indicadores_mantenimiento", "indicadores@example.com", "clave"
        )
        self.client.force_login(self.usuario)
        self.tecnico = Tecnico.objects.create(nombre="TECNICO INDICADOR")

    def crear_mantenimiento(self, ticket, falla, fecha_programada, **campos):
        return Mantenimiento.objects.create(
            numero_ticket=ticket, codigo=ticket, cliente="CLIENTE",
            direccion="CALLE", tipo_falla=falla, fecha_programada=fecha_programada,
            tecnico=self.tecnico, creado_por=self.usuario, **campos,
        )

    def test_calcula_pendientes_promedio_y_efectividad_por_tecnico(self):
        hoy = timezone.localdate()
        ayer = hoy - timedelta(days=1)
        inicio_programacion = timezone.make_aware(
            datetime.combine(ayer, datetime.min.time()), timezone.get_current_timezone()
        )
        self.crear_mantenimiento("PRI-1", "F.COMUNICACION", hoy)
        self.crear_mantenimiento("NOR-1", "CCTV", hoy)
        self.crear_mantenimiento(
            "FIN-1", "ACTIVACION", ayer, estado_operativo="FINALIZADO",
            realizado=ayer, inicio_tecnico=inicio_programacion + timedelta(hours=12),
        )
        self.crear_mantenimiento(
            "FUT-1", "F.CORRIENTE", hoy + timedelta(days=1)
        )

        respuesta = self.client.get(reverse("listar_mantenimientos"))
        indicador = respuesta.context["indicadores_por_tecnico"][0]

        self.assertEqual(respuesta.context["pendientes_fecha"], 2)
        self.assertEqual(respuesta.context["pendientes_prioritarios"], 1)
        self.assertEqual(respuesta.context["pendientes_otros"], 1)
        self.assertEqual(respuesta.context["promedio_grupo_horas"], 12.0)
        self.assertEqual(respuesta.context["efectividad_grupo"], 25.0)
        self.assertEqual(indicador["promedio_horas"], 12.0)
        self.assertEqual(indicador["efectividad"], 25.0)

        dashboard = self.client.get(
            reverse("dashboard_instalaciones"), {"seccion": "mantenimientos"}
        )
        self.assertEqual(dashboard.context["promedio_grupo_horas"], 12.0)
        self.assertEqual(dashboard.context["efectividad_grupo"], 33.3)
        self.assertEqual(dashboard.context["cumplimiento_prioritarios"], 50.0)
        self.assertEqual(dashboard.context["cumplimiento_otros"], 0.0)
        fila_dashboard = dashboard.context["indicadores_por_tecnico"][0]
        self.assertEqual(fila_dashboard["asignados"], 3)
        self.assertEqual(fila_dashboard["pendientes"], 2)
        self.assertEqual(fila_dashboard["realizados"], 1)
        self.assertContains(dashboard, "Resumen operativo por técnico")
        self.assertContains(dashboard, "TECNICO INDICADOR")
        self.assertContains(dashboard, 'id="indicadores-mantenimiento-dashboard"')
        self.assertContains(dashboard, 'id="detalle-prioritarios"')
        self.assertContains(dashboard, "FIN-1")

    def test_dashboard_separa_los_procesos_en_pestanas(self):
        respuesta = self.client.get(
            reverse("dashboard_instalaciones"), {"seccion": "instalaciones"}
        )
        self.assertContains(respuesta, "Indicadores operativos")
        self.assertContains(respuesta, "Instalaciones")
        self.assertContains(respuesta, "Mantenimientos")
        self.assertContains(respuesta, "Almacén")
        self.assertContains(respuesta, "Facturación")
        self.assertContains(respuesta, 'id="detalle-instalaciones"')
        self.assertNotContains(respuesta, 'id="indicadores-mantenimiento-dashboard"')

    def test_dashboard_filtra_cumplimiento_por_intervalo_programado(self):
        hoy = timezone.localdate()
        self.crear_mantenimiento("DENTRO", "CCTV", hoy)
        self.crear_mantenimiento("FUERA", "CCTV", hoy - timedelta(days=10))

        dashboard = self.client.get(reverse("dashboard_instalaciones"), {
            "seccion": "mantenimientos",
            "indicador_desde": hoy.isoformat(),
            "indicador_hasta": hoy.isoformat(),
        })

        fila = dashboard.context["indicadores_por_tecnico"][0]
        self.assertEqual(fila["asignados"], 1)
        self.assertEqual(fila["pendientes"], 1)
        self.assertEqual(dashboard.context["ocupacion_desde"], hoy.isoformat())
        self.assertEqual(dashboard.context["ocupacion_hasta"], hoy.isoformat())

    def test_dashboard_filtra_indicadores_de_mantenimiento_por_ciudad(self):
        hoy = timezone.localdate()
        self.crear_mantenimiento("PASTO-1", "CCTV", hoy, ciudad="PASTO")
        self.crear_mantenimiento("CALI-1", "CCTV", hoy, ciudad="CALI")

        dashboard = self.client.get(reverse("dashboard_instalaciones"), {
            "seccion": "mantenimientos",
            "indicador_desde": hoy.isoformat(),
            "indicador_hasta": hoy.isoformat(),
            "ciudad": "PASTO",
        })

        self.assertEqual(dashboard.context["servicios_programados"], 1)
        self.assertEqual(dashboard.context["pendientes_fecha"], 1)
        self.assertIn("PASTO", dashboard.context["ciudades"])
        self.assertIn("CALI", dashboard.context["ciudades"])
        self.assertContains(dashboard, 'id="ciudades-indicadores"')
        self.assertContains(dashboard, '<option value="PASTO" selected>PASTO</option>', html=True)

    def test_boton_prioritario_filtra_solo_pendientes_prioritarios_a_la_fecha(self):
        hoy = timezone.localdate()
        self.crear_mantenimiento("PRI-2", "F.CORRIENTE", hoy)
        self.crear_mantenimiento("NOR-2", "CCTV", hoy)
        self.crear_mantenimiento("FUT-2", "ACTIVACION", hoy + timedelta(days=1))

        respuesta = self.client.get(
            reverse("listar_mantenimientos"), {"alerta": "prioritarios"}
        )

        self.assertEqual(list(respuesta.context["mantenimientos"]), [
            Mantenimiento.objects.get(numero_ticket="PRI-2")
        ])
        self.assertEqual(respuesta.context["alerta_filtro"], "prioritarios")

    def test_fecha_realizado_aislada_no_oculta_un_servicio_pendiente(self):
        hoy = timezone.localdate()
        self.crear_mantenimiento(
            "PRI-FECHA-AISLADA", "F.COMUNICACION", hoy,
            estado_operativo="PENDIENTE", realizado=hoy,
        )

        respuesta = self.client.get(reverse("listar_mantenimientos"))

        self.assertEqual(respuesta.context["pendientes_prioritarios"], 1)

    def test_modal_y_accion_eliminar_funcionan_para_superadministrador(self):
        mantenimiento = self.crear_mantenimiento(
            "ELIMINAR-1", "CCTV", timezone.localdate()
        )
        listado = self.client.get(reverse("listar_mantenimientos"))

        self.assertContains(listado, 'id="modalEliminarMantenimiento"')
        self.assertContains(listado, 'id="formEliminarMantenimiento"')

        respuesta = self.client.post(
            reverse("mantenimiento_eliminar", args=[mantenimiento.pk])
        )

        self.assertRedirects(respuesta, reverse("listar_mantenimientos"))
        self.assertFalse(Mantenimiento.objects.filter(pk=mantenimiento.pk).exists())


class OcupacionMensualTecnicosTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_superuser(
            "config_horarios", "horarios@example.com", "clave"
        )
        self.client.force_login(self.usuario)
        self.tecnico_1 = Tecnico.objects.create(nombre="TECNICO UNO")
        self.tecnico_2 = Tecnico.objects.create(nombre="TECNICO DOS")

    def test_horario_base_suma_42_horas_y_disponible_reemplaza_sabado(self):
        self.client.get(reverse("configuracion_horarios_tecnicos"))
        horas_base = sum(
            jornada.horas_dia
            for jornada in JornadaLaboralTecnico.objects.filter(tipo="BASE", activo=True)
        )
        RotacionTecnicoDisponible.objects.create(
            fecha_sabado=date(2026, 8, 1), tecnico=self.tecnico_1
        )

        resultado = indicadores_ocupacion_tecnicos(date(2026, 8, 1), date(2026, 8, 31))
        filas = {fila["tecnico"]: fila for fila in resultado["ocupacion_tecnicos"]}

        self.assertEqual(horas_base, 42)
        self.assertTrue(filas["TECNICO UNO"]["es_disponible"])
        self.assertEqual(
            filas["TECNICO UNO"]["horas_esperadas"],
            filas["TECNICO DOS"]["horas_esperadas"],
        )

    def test_permite_un_tecnico_diferente_por_cada_sabado(self):
        RotacionTecnicoDisponible.objects.create(
            fecha_sabado=date(2026, 8, 1), tecnico=self.tecnico_1
        )
        RotacionTecnicoDisponible.objects.create(
            fecha_sabado=date(2026, 8, 8), tecnico=self.tecnico_2
        )

        resultado = indicadores_ocupacion_tecnicos(date(2026, 8, 1), date(2026, 8, 31))
        filas = {fila["tecnico"]: fila for fila in resultado["ocupacion_tecnicos"]}

        self.assertEqual(resultado["ocupacion_rotaciones_mes"], 2)
        self.assertEqual(filas["TECNICO UNO"]["sabados_disponible"], [date(2026, 8, 1)])
        self.assertEqual(filas["TECNICO DOS"]["sabados_disponible"], [date(2026, 8, 8)])

    def test_festivo_descuenta_horas_y_servicio_suma_tiempo_real(self):
        mes = date(2026, 8, 1)
        sin_festivo = indicadores_ocupacion_tecnicos(mes, date(2026, 8, 31))
        esperado_inicial = sin_festivo["ocupacion_tecnicos"][0]["horas_esperadas"]
        DiaNoLaboralTecnico.objects.create(fecha=date(2026, 8, 3), nombre="FESTIVO")
        inicio = timezone.make_aware(datetime(2026, 8, 4, 8), timezone.get_current_timezone())
        Mantenimiento.objects.create(
            numero_ticket="HORAS-1", codigo="1", cliente="CLIENTE", direccion="CALLE",
            tecnico=self.tecnico_1, estado_operativo="FINALIZADO",
            inicio_tecnico=inicio, fin_tecnico=inicio + timedelta(hours=2, minutes=30),
            creado_por=self.usuario,
        )

        resultado = indicadores_ocupacion_tecnicos(mes, date(2026, 8, 31))
        fila = next(item for item in resultado["ocupacion_tecnicos"] if item["tecnico"] == "TECNICO UNO")

        self.assertEqual(fila["horas_esperadas"], esperado_inicial - 8.5)
        self.assertEqual(fila["horas_reales"], 2.5)
        self.assertEqual(fila["servicios"], 1)
        self.assertEqual(resultado["ocupacion_festivos_mes"], 1)

    def test_configuracion_excluye_tecnicos_de_los_indicadores(self):
        response = self.client.post(
            reverse("configuracion_horarios_tecnicos"),
            {
                "accion": "guardar_tecnicos_indicadores",
                "tecnicos_indicadores": [str(self.tecnico_1.pk)],
            },
        )
        self.tecnico_1.refresh_from_db()
        self.tecnico_2.refresh_from_db()
        resultado = indicadores_ocupacion_tecnicos(date(2026, 8, 1), date(2026, 8, 31))

        self.assertRedirects(response, reverse("configuracion_horarios_tecnicos"))
        self.assertTrue(self.tecnico_1.incluir_indicadores)
        self.assertFalse(self.tecnico_2.incluir_indicadores)
        self.assertEqual(
            [fila["tecnico"] for fila in resultado["ocupacion_tecnicos"]],
            ["TECNICO UNO"],
        )

    def test_efectividad_es_horas_realizadas_divididas_por_horas_esperadas(self):
        inicio = timezone.make_aware(
            datetime(2026, 8, 3, 7, 15), timezone.get_current_timezone()
        )
        Mantenimiento.objects.create(
            numero_ticket="EFECTIVIDAD-476", codigo="1", cliente="CLIENTE",
            direccion="CALLE", tecnico=self.tecnico_1,
            estado_operativo="FINALIZADO", inicio_tecnico=inicio,
            fin_tecnico=inicio + timedelta(hours=20), creado_por=self.usuario,
        )

        resultado = indicadores_ocupacion_tecnicos(
            date(2026, 8, 3), date(2026, 8, 8)
        )
        fila = next(
            item for item in resultado["ocupacion_tecnicos"]
            if item["tecnico"] == "TECNICO UNO"
        )

        self.assertEqual(fila["horas_reales"], 20)
        self.assertEqual(fila["horas_esperadas"], 42)
        self.assertEqual(fila["ocupacion"], 47.6)


class ImportacionMantenimientosExcelTests(TestCase):
    def crear_excel(self, encabezados, fila):
        libro = Workbook()
        hoja = libro.active
        hoja.append(encabezados)
        hoja.append(fila)
        archivo = BytesIO()
        libro.save(archivo)
        archivo.seek(0)
        return archivo

    def test_analiza_excel_con_la_plantilla_exportada(self):
        archivo = self.crear_excel(
            [
                "Número ticket", "Estado ticket", "Fecha registro", "Código",
                "Cliente", "Ciudad", "Dirección", "Tipo servicio", "Tipo falla",
                "Técnico", "Hora entrada", "Hora salida", "Duración", "Orden",
                "Realizado", "Novedad", "Observación", "Pendiente",
            ],
            [
                "EXCEL-100", "ASIGNADA", datetime(2026, 7, 20, 6, 4, 33), "3911",
                "CLIENTE EXCEL", "PASTO", "CALLE 1", "Mantenimiento correctivo",
                "F. Comunicación", "TECNICO EXCEL", "08:00", "09:30", "01:30:00",
                "OT-100", datetime(2026, 7, 21), "SERVICIO LISTO", "PRUEBAS", "",
            ],
        )

        resultados = analizar_excel_mantenimientos(archivo)
        data = resultados[0]["data"]

        self.assertEqual(len(resultados), 1)
        self.assertTrue(resultados[0]["importable"])
        self.assertEqual(data["numero_ticket"], "EXCEL-100")
        self.assertEqual(data["fecha_creacion_servicio"], datetime(2026, 7, 20, 6, 4, 33))
        self.assertEqual(data["tipo_falla"], "F.COMUNICACION")
        self.assertEqual(data["horas"], Decimal("1.5"))
        self.assertEqual(data["codigo_acta"], "OT-100")

    def test_excel_marca_ticket_repetido_como_no_importable(self):
        Mantenimiento.objects.create(
            numero_ticket="DUP-1", codigo="1", cliente="CLIENTE", direccion="CALLE"
        )
        archivo = self.crear_excel(
            ["Número ticket", "Código", "Cliente"],
            ["DUP-1", "1", "CLIENTE"],
        )

        resultado = analizar_excel_mantenimientos(archivo)[0]

        self.assertFalse(resultado["importable"])
        self.assertIn("Ticket ya existe en la base de datos.", resultado["advertencias"])

    def test_exportacion_incluye_ticket_y_estado_para_reimportar(self):
        usuario = User.objects.create_superuser("exportador_excel", "e@example.com", "clave")
        self.client.force_login(usuario)
        Mantenimiento.objects.create(
            numero_ticket="EXP-1", estado_ticket="ASIGNADA", codigo="1",
            cliente="CLIENTE", direccion="CALLE", creado_por=usuario,
        )

        respuesta = self.client.get(reverse("exportar_mantenimientos"))
        libro = load_workbook(BytesIO(respuesta.content), read_only=True, data_only=True)
        encabezados = [celda.value for celda in next(libro.active.iter_rows())]
        libro.close()

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(encabezados[:2], ["Número ticket", "Estado ticket"])

    def test_formulario_recibe_excel_con_nombre_de_campo_compatible(self):
        usuario = User.objects.create_superuser("importador_excel", "i@example.com", "clave")
        self.client.force_login(usuario)
        contenido = self.crear_excel(
            ["Número ticket", "Código", "Cliente"],
            ["POST-1", "10", "CLIENTE POST"],
        ).getvalue()
        archivo = SimpleUploadedFile(
            "mantenimientos.xlsx", contenido,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        respuesta = self.client.post(
            reverse("importar_mantenimientos_pdf"),
            {"archivo_pdf": archivo},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "POST-1")
        self.assertContains(respuesta, "Vista previa de importación")


class SmartCheckTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_superuser(
            "super_smartcheck", "smart@example.com", "Clave-12345"
        )
        self.client.force_login(self.usuario)

    def test_menu_muestra_acceso_a_smartcheck(self):
        response = self.client.get(reverse("home"))

        self.assertContains(response, "Proyectos comerciales")
        self.assertContains(response, reverse("smartcheck_listar"))
        self.assertContains(response, "Ver proyectos comerciales")

    def test_registra_y_edita_visita_comercial_fonel(self):
        listado = self.client.get(reverse("smartcheck_listar"))
        self.assertContains(listado, "Visita comercial")
        self.assertContains(listado, reverse("smartcheck_visitas"))

        datos = {
            "cliente": "cliente de prueba",
            "contacto": "persona contacto",
            "telefono": "3001234567",
            "correo": "contacto@example.com",
            "ciudad": "pasto",
            "direccion": "calle 1",
            "fecha_visita": "2026-09-09",
            "tipo_oportunidad": "ALARMA",
            "etapa": "VISITA_REALIZADA",
            "necesidad": "sistema de alarma",
            "valor_estimado": "2500000",
            "probabilidad": "40",
            "proxima_gestion": "2026-09-12",
            "compromiso": "enviar propuesta",
            "observaciones": "cliente interesado",
        }
        respuesta = self.client.post(reverse("smartcheck_visitas"), datos)
        visita = VisitaComercialFonel.objects.get()

        self.assertRedirects(respuesta, reverse("smartcheck_visitas"))
        self.assertEqual(visita.cliente, "CLIENTE DE PRUEBA")
        self.assertEqual(visita.creado_por, self.usuario)
        self.assertEqual(visita.probabilidad, 40)

        respuesta = self.client.post(
            reverse("smartcheck_visita_forecast", args=[visita.pk])
        )
        visita.refresh_from_db()
        self.assertRedirects(respuesta, reverse("smartcheck_visitas"))
        self.assertEqual(visita.etapa, "FORECAST")
        self.assertEqual(visita.pasado_forecast_por, self.usuario)
        self.assertIsNotNone(visita.fecha_forecast)

        datos["etapa"] = "NEGOCIACION"
        respuesta = self.client.post(
            reverse("smartcheck_visita_editar", args=[visita.pk]), datos
        )
        visita.refresh_from_db()
        self.assertRedirects(respuesta, reverse("smartcheck_visitas"))
        self.assertEqual(visita.etapa, "NEGOCIACION")

    def test_ejecutivo_existente_accede_y_solo_gestiona_sus_oportunidades(self):
        comercial = User.objects.create_user(
            "comercial_movil", "comercial@example.com", "Clave-12345"
        )
        ejecutivo = Ejecutivo.objects.create(
            nombre="EJECUTIVO APP", usuario=comercial
        )
        otro_ejecutivo = Ejecutivo.objects.create(nombre="OTRO EJECUTIVO")
        propia = VisitaComercialFonel.objects.create(
            cliente="CLIENTE PROPIO",
            ejecutivo=ejecutivo,
            fecha_visita=date(2026, 11, 23),
            proxima_gestion=date(2026, 11, 23),
        )
        VisitaComercialFonel.objects.create(
            cliente="CLIENTE AJENO",
            ejecutivo=otro_ejecutivo,
            fecha_visita=date(2026, 11, 23),
        )
        self.client.force_login(comercial)

        inicio = self.client.get(reverse("home"))
        portal = self.client.get(reverse("portal_comercial"))

        self.assertContains(inicio, "App comercial FUNEL")
        self.assertEqual(portal.status_code, 200)
        self.assertContains(portal, "CLIENTE PROPIO")
        self.assertNotContains(portal, "CLIENTE AJENO")
        self.assertContains(portal, ">1</div>", html=False)

        respuesta = self.client.post(
            reverse("registrar_gestion_comercial", args=[propia.pk]),
            {
                "tipo": "LLAMADA",
                "nota": "cliente solicita propuesta",
                "etapa": "FORECAST",
                "proxima_gestion": "2026-11-30",
            },
        )
        propia.refresh_from_db()
        gestion = GestionComercial.objects.get(oportunidad=propia)

        self.assertRedirects(respuesta, reverse("portal_comercial"))
        self.assertEqual(propia.etapa, "FORECAST")
        self.assertEqual(propia.proxima_gestion, date(2026, 11, 30))
        self.assertEqual(propia.pasado_forecast_por, comercial)
        self.assertEqual(gestion.nota, "CLIENTE SOLICITA PROPUESTA")

    def test_crea_proyecto_y_genera_checklist_por_sistemas(self):
        response = self.client.post(reverse("smartcheck_crear"), {
            "nombre": "Edificio Central",
            "cliente": "Cliente Smart",
            "estado": "VISITA_PROGRAMADA",
            "sistemas": ["CCTV", "ALARMA"],
            "pisos": "3",
            "tipo_cctv": "IP",
            "camaras_internas": "12",
            "camaras_exteriores": "4",
            "dias_grabacion": "30",
            "panel_alarma": "Panel híbrido",
            "capacidad_panel": "16",
            "bateria_alarma": "Batería 12 V / 7 Ah",
            "transformador_alarma": "Transformador 16.5 VAC",
            "panel_piso": "1",
            "panel_area": "Recepción",
            "sirenas": "1",
            "comunicacion_alarma": "IP_CELULAR",
            "reserva_cable": "15",
            "porcentaje_canaleta": "60",
            "areas_alarma_json": json.dumps([{
                "nombre": "Recepción", "piso": "2", "largo": "5", "ancho": "4",
                "alto": "3", "nivel_riesgo": "ALTO",
                "descripcion": "Acceso principal",
            }]),
            "dispositivos_alarma_json": json.dumps([
                {"tipo": "MOVIMIENTO", "area": "Recepción", "ubicacion": "Esquina", "conexion": "CABLEADO", "descripcion": ""},
                {"tipo": "MAGNETICO", "area": "Recepción", "ubicacion": "Puerta", "conexion": "CABLEADO", "descripcion": ""},
                {"tipo": "PANICO", "area": "Recepción", "ubicacion": "Escritorio", "conexion": "INALAMBRICO", "descripcion": ""},
            ]),
            "modulos_alarma_json": "[]",
        })

        proyecto = ProyectoSmartCheck.objects.get()
        self.assertRedirects(response, reverse("smartcheck_listar"))
        self.assertTrue(proyecto.numero.startswith("SC-"))
        self.assertEqual(proyecto.sistemas, ["CCTV", "ALARMA"])
        self.assertEqual(proyecto.datos_tecnicos["camaras_internas"], 12)
        self.assertTrue(
            proyecto.items_checklist.filter(sistema="CCTV").exists()
        )
        self.assertFalse(
            proyecto.items_checklist.filter(sistema="ALARMA").exists()
        )
        self.assertFalse(
            proyecto.items_checklist.filter(sistema="ACCESO").exists()
        )
        self.assertEqual(proyecto.datos_tecnicos["zonas_calculadas"], 3)
        self.assertEqual(
            proyecto.datos_tecnicos["capacidad_recomendada"], 8
        )
        materiales = proyecto.datos_tecnicos["calculo_materiales_alarma"]
        self.assertGreater(materiales["cable_total_m"], 0)
        self.assertGreater(materiales["canaleta_tramos_2m"], 0)
        self.assertGreaterEqual(materiales["cable_4x22_m"], 15)
        detalle = self.client.get(
            reverse("smartcheck_detalle", args=[proyecto.pk])
        )
        self.assertContains(detalle, "Levantamiento técnico")
        self.assertContains(detalle, "RECEPCIÓN")
        self.assertContains(detalle, "Botón de pánico")
        self.assertContains(detalle, "Cableado y canalización estimada")
        listado = self.client.get(
            reverse("smartcheck_listar"), {"sistema": "CCTV"}
        )
        self.assertEqual(listado.status_code, 200)
        self.assertContains(listado, "EDIFICIO CENTRAL")

    def test_superusuario_configura_sensor_del_catalogo_comercial(self):
        response = self.client.post(reverse("configuracion_catalogo_comercial"), {
            "accion": "guardar_producto", "producto_id": "", "categoria": "SENSOR",
            "nombre": "Sensor doble tecnología", "referencia": "DT-100",
            "marca": "Sesur", "precio": "125000", "unidad": "Unidad",
            "activo": "on",
        })
        self.assertRedirects(response, reverse("configuracion_catalogo_comercial"))
        sensor = ProductoProyectoComercial.objects.get()
        self.assertEqual(sensor.categoria, "SENSOR")
        self.assertEqual(sensor.nombre, "SENSOR DOBLE TECNOLOGÍA")
        self.client.post(reverse("configuracion_catalogo_comercial"), {
            "accion": "guardar_producto", "producto_id": "", "categoria": "CABLE",
            "nombre": "Cable 4x22", "referencia": "CB-422", "marca": "Sesur",
            "precio": "2500", "unidad": "Metro", "activo": "on",
        })
        self.assertTrue(ProductoProyectoComercial.objects.filter(categoria="CABLE", unidad="METRO").exists())
        for categoria, nombre, referencia in [
            ("PANEL", "Panel híbrido 16 zonas", "PH-16"),
            ("EQUIPO", "Fuente auxiliar", "FA-12"),
        ]:
            self.client.post(reverse("configuracion_catalogo_comercial"), {
                "accion": "guardar_producto", "producto_id": "", "categoria": categoria,
                "nombre": nombre, "referencia": referencia, "marca": "Sesur",
                "precio": "350000", "unidad": "Unidad", "activo": "on",
            })
        formulario = self.client.get(reverse("smartcheck_crear"))
        self.assertContains(formulario, "DT-100")
        self.assertContains(formulario, "CB-422")
        self.assertContains(formulario, "PH-16")
        self.assertContains(formulario, "FA-12")

    def test_actualiza_lista_de_chequeo_y_avance(self):
        proyecto = ProyectoSmartCheck.objects.create(
            nombre="Proyecto prueba",
            cliente="Cliente",
            sistemas=["CCTV"],
            creado_por=self.usuario,
        )
        item = ItemChecklistSmartCheck.objects.create(
            proyecto=proyecto,
            sistema="CCTV",
            item="Validar cobertura",
        )

        response = self.client.post(
            reverse("smartcheck_guardar_checklist", args=[proyecto.pk]),
            {
                f"item_{item.pk}_estado": "CUMPLE",
                f"item_{item.pk}_cantidad": "4",
                f"item_{item.pk}_ubicacion": "Recepción",
                f"item_{item.pk}_observacion": "Cobertura confirmada",
            },
        )

        self.assertRedirects(
            response, reverse("smartcheck_detalle", args=[proyecto.pk])
        )
        item.refresh_from_db()
        self.assertEqual(item.estado, "CUMPLE")
        self.assertEqual(item.ubicacion, "Recepción")
        self.assertEqual(proyecto.avance, 100)

    def test_prepara_propuesta_final_desde_catalogo(self):
        proyecto = ProyectoSmartCheck.objects.create(
            nombre="Alarma sede principal", cliente="Cliente propuesta",
            sistemas=["ALARMA"], creado_por=self.usuario,
        )
        producto = ProductoProyectoComercial.objects.create(
            categoria="PANEL", nombre="Panel 24 zonas", referencia="P-24",
            precio="1000000", unidad="Unidad",
        )
        response = self.client.post(reverse("smartcheck_propuesta", args=[proyecto.pk]), {
            "nombre_propuesta": "Sistema de alarma principal",
            "mano_obra": "200000", "descuento": "50000", "porcentaje_iva": "19",
            "observaciones": "Incluye instalación y programación.",
            "items_json": json.dumps([{
                "producto_id": producto.pk, "cantidad": 1,
                "valor_unitario": 1000000, "incluido_kit": False,
            }]),
        })
        self.assertRedirects(response, reverse("smartcheck_propuesta", args=[proyecto.pk]))
        proyecto.refresh_from_db()
        self.assertEqual(proyecto.estado, "PROPUESTA_DISENO")
        self.assertEqual(proyecto.cotizacion.items.count(), 1)
        self.assertEqual(float(proyecto.cotizacion.total), 1368500)
        detalle = self.client.get(reverse("smartcheck_detalle", args=[proyecto.pk]))
        self.assertContains(detalle, "Resumen de propuesta")

    def test_elimina_producto_y_kit_del_catalogo(self):
        producto = ProductoProyectoComercial.objects.create(
            categoria="SENSOR", nombre="Sensor temporal", precio="10000"
        )
        kit = KitProyectoComercial.objects.create(
            nombre="Kit temporal", porcentaje_descuento="10"
        )
        item_kit = ItemKitProyectoComercial.objects.create(
            kit=kit, producto=producto, cantidad=2
        )
        self.assertEqual(float(kit.valor_equipos), 20000)
        self.assertEqual(float(kit.precio_total), 18000)
        self.client.post(reverse("configuracion_catalogo_comercial"), {
            "accion": "actualizar_kit", "kit_id": kit.pk,
            "porcentaje_descuento": "20",
        })
        kit.refresh_from_db()
        self.assertEqual(float(kit.precio_total), 16000)
        self.client.post(reverse("configuracion_catalogo_comercial"), {
            "accion": "quitar_item_kit", "kit_id": kit.pk,
            "item_id": item_kit.pk,
        })
        self.assertFalse(ItemKitProyectoComercial.objects.filter(pk=item_kit.pk).exists())
        ItemKitProyectoComercial.objects.create(kit=kit, producto=producto, cantidad=2)
        response = self.client.post(reverse("configuracion_catalogo_comercial"), {
            "accion": "eliminar_producto", "producto_id": producto.pk,
        })
        self.assertRedirects(response, reverse("configuracion_catalogo_comercial"))
        self.assertFalse(ProductoProyectoComercial.objects.filter(pk=producto.pk).exists())
        self.assertFalse(ItemKitProyectoComercial.objects.filter(kit=kit).exists())
        response = self.client.post(reverse("configuracion_catalogo_comercial"), {
            "accion": "eliminar_kit", "kit_id": kit.pk,
        })
        self.assertRedirects(response, reverse("configuracion_catalogo_comercial"))
        self.assertFalse(KitProyectoComercial.objects.filter(pk=kit.pk).exists())

    def test_auditoria_registra_creacion_edicion_y_eliminacion(self):
        url = reverse("configuracion_catalogo_comercial")
        datos = {
            "accion": "guardar_producto", "producto_id": "", "categoria": "EQUIPO",
            "nombre": "Equipo auditable", "referencia": "AUD-1", "marca": "SESUR",
            "precio": "10000", "unidad": "UNIDAD", "activo": "on",
        }
        self.client.post(url, datos)
        producto = ProductoProyectoComercial.objects.get(referencia="AUD-1")
        self.assertTrue(RegistroAuditoria.objects.filter(
            usuario=self.usuario, accion="CREAR", objeto_id=str(producto.pk),
            modelo__icontains="Producto",
        ).exists())
        datos.update({"producto_id": str(producto.pk), "precio": "12000"})
        self.client.post(url, datos)
        edicion = RegistroAuditoria.objects.filter(
            usuario=self.usuario, accion="EDITAR", objeto_id=str(producto.pk),
            modelo__icontains="Producto",
        ).latest("fecha")
        self.assertIn("precio", edicion.cambios)
        self.client.post(url, {"accion": "eliminar_producto", "producto_id": producto.pk})
        self.assertTrue(RegistroAuditoria.objects.filter(
            usuario=self.usuario, accion="ELIMINAR", objeto_id=str(producto.pk),
            modelo__icontains="Producto",
        ).exists())
        self.assertEqual(self.client.get(reverse("registro_movimientos")).status_code, 200)
