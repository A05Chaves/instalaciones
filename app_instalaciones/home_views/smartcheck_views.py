from collections import OrderedDict
from decimal import Decimal, InvalidOperation
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from app_instalaciones.models.cuadroInstalaciones import Ejecutivo

from app_instalaciones.models.smartcheck import (
    CotizacionProyectoComercial,
    ItemChecklistSmartCheck,
    ItemCotizacionProyectoComercial,
    ItemKitProyectoComercial,
    KitProyectoComercial,
    ProductoProyectoComercial,
    ProyectoSmartCheck,
    VisitaComercialFonel,
    GestionComercial,
)
from app_instalaciones.models.smartcheck_forms import (
    ProductoProyectoComercialForm, ProyectoSmartCheckForm,
    VisitaComercialFonelForm,
)


CHECKLISTS = {
    "CCTV": [
        "Definir tecnología IP, análoga o híbrida",
        "Confirmar ubicación y cobertura de cada cámara",
        "Validar condiciones de iluminación",
        "Definir días de almacenamiento requeridos",
        "Validar cuarto técnico, grabador y respaldo eléctrico",
        "Definir red, switches, cableado y canalización",
        "Confirmar acceso remoto y usuarios",
    ],
    # El levantamiento de alarma se registra como ficha técnica detallada.
    # Los estados Cumple/No cumple se reservarán para instalación y entrega.
    "ALARMA": [],
    "ACCESO": [
        "Identificar puertas y sentido de apertura",
        "Definir método de identificación",
        "Validar cerradura o electroimán",
        "Definir sensor, botón de salida y cierrapuertas",
        "Validar controladora y capacidad de usuarios",
        "Definir horarios y niveles de acceso",
        "Calcular energía, respaldo y cableado",
    ],
    "INTELIGENTE": [
        "Definir procesos que se van a automatizar",
        "Identificar iluminación y cargas controlables",
        "Validar medición y control de energía",
        "Definir citofonía e intercomunicación",
        "Validar integración con ascensores",
        "Definir protocolos e integraciones",
        "Confirmar plataforma central de administración",
    ],
}


def puede_gestionar_smartcheck(user):
    return (
        user.is_superuser
        or user.groups.filter(name__in=["Administrador", "Coordinador"]).exists()
    )


def puede_ver_smartcheck(user):
    return (
        puede_gestionar_smartcheck(user)
        or user.groups.filter(name__in=["Auditor", "Visor"]).exists()
    )


def ejecutivo_usuario(user):
    try:
        return user.perfil_ejecutivo
    except Ejecutivo.DoesNotExist:
        return None


def puede_usar_portal_comercial(user):
    return (
        puede_ver_smartcheck(user)
        or user.groups.filter(name="Comercial").exists()
        or ejecutivo_usuario(user) is not None
    )


def puede_gestionar_oportunidad(user, oportunidad):
    if puede_gestionar_smartcheck(user):
        return True
    ejecutivo = ejecutivo_usuario(user)
    return ejecutivo is not None and oportunidad.ejecutivo_id == ejecutivo.pk


@login_required(login_url="login")
@user_passes_test(puede_usar_portal_comercial, login_url="home")
def portal_comercial(request):
    ejecutivo = ejecutivo_usuario(request.user)
    supervisor = puede_ver_smartcheck(request.user)
    puede_gestionar = puede_gestionar_smartcheck(request.user) or ejecutivo is not None

    if request.method == "POST":
        if not puede_gestionar:
            messages.error(request, "Tu perfil solo permite consultar la gestión comercial.")
            return redirect("portal_comercial")
        form_nueva = VisitaComercialFonelForm(request.POST)
        if form_nueva.is_valid():
            oportunidad = form_nueva.save(commit=False)
            if ejecutivo and not puede_gestionar_smartcheck(request.user):
                oportunidad.ejecutivo = ejecutivo
            if not oportunidad.ejecutivo:
                form_nueva.add_error("ejecutivo", "Selecciona el ejecutivo responsable.")
            else:
                oportunidad.creado_por = request.user
                oportunidad.save()
                messages.success(request, "Oportunidad comercial creada correctamente.")
                return redirect("portal_comercial")
    else:
        form_nueva = VisitaComercialFonelForm(initial={
            "fecha_visita": timezone.localdate(),
            "ejecutivo": ejecutivo,
            "etapa": "PROSPECTO",
        })

    busqueda = (request.GET.get("busqueda") or "").strip()
    etapa = (request.GET.get("etapa") or "").strip()
    base = VisitaComercialFonel.objects.select_related("ejecutivo").prefetch_related(
        "gestiones__usuario"
    )
    if ejecutivo and not supervisor:
        base = base.filter(ejecutivo=ejecutivo)

    hoy = timezone.localdate()
    resumen = {
        "total": base.exclude(etapa__in=["GANADA", "PERDIDA"]).count(),
        "gestiones_hoy": base.filter(proxima_gestion=hoy).count(),
        "vencidas": base.filter(proxima_gestion__lt=hoy).exclude(
            etapa__in=["GANADA", "PERDIDA"]
        ).count(),
        "forecast": base.filter(etapa="FORECAST").count(),
    }
    oportunidades = base
    if busqueda:
        oportunidades = oportunidades.filter(
            Q(cliente__icontains=busqueda)
            | Q(contacto__icontains=busqueda)
            | Q(ciudad__icontains=busqueda)
            | Q(necesidad__icontains=busqueda)
        )
    if etapa:
        oportunidades = oportunidades.filter(etapa=etapa)

    return render(request, "smartcheck/portal_comercial.html", {
        "oportunidades": oportunidades,
        "form_nueva": form_nueva,
        "ejecutivo_actual": ejecutivo,
        "es_supervisor_comercial": supervisor,
        "puede_gestionar_portal": puede_gestionar,
        "busqueda": busqueda,
        "etapa_filtro": etapa,
        "etapas": VisitaComercialFonel.ETAPAS,
        "tipos_gestion": GestionComercial.TIPOS,
        "fecha_hoy": hoy,
        **resumen,
    })


@login_required(login_url="login")
@user_passes_test(puede_usar_portal_comercial, login_url="home")
@require_POST
def registrar_gestion_comercial(request, pk):
    oportunidad = get_object_or_404(VisitaComercialFonel, pk=pk)
    if not puede_gestionar_oportunidad(request.user, oportunidad):
        messages.error(request, "No tienes permiso para gestionar esta oportunidad.")
        return redirect("portal_comercial")

    tipo = (request.POST.get("tipo") or "").strip().upper()
    nota = (request.POST.get("nota") or "").strip()
    etapa_nueva = (request.POST.get("etapa") or oportunidad.etapa).strip().upper()
    proxima_gestion = parse_date(request.POST.get("proxima_gestion") or "")
    if tipo not in dict(GestionComercial.TIPOS):
        messages.error(request, "Selecciona un tipo de gestión válido.")
    elif etapa_nueva not in dict(VisitaComercialFonel.ETAPAS):
        messages.error(request, "Selecciona una etapa comercial válida.")
    elif not nota:
        messages.error(request, "Escribe el resultado de la gestión realizada.")
    else:
        etapa_anterior = oportunidad.etapa
        GestionComercial.objects.create(
            oportunidad=oportunidad,
            tipo=tipo,
            nota=nota.upper(),
            etapa_anterior=etapa_anterior,
            etapa_nueva=etapa_nueva,
            proxima_gestion=proxima_gestion,
            usuario=request.user,
        )
        oportunidad.etapa = etapa_nueva
        oportunidad.proxima_gestion = proxima_gestion
        oportunidad.compromiso = nota
        campos = ["etapa", "proxima_gestion", "compromiso", "actualizado"]
        if etapa_nueva == "FORECAST" and etapa_anterior != "FORECAST":
            oportunidad.fecha_forecast = timezone.now()
            oportunidad.pasado_forecast_por = request.user
            campos.extend(["fecha_forecast", "pasado_forecast_por"])
        oportunidad.save(update_fields=campos)
        messages.success(request, "Gestión comercial registrada correctamente.")
    return redirect("portal_comercial")


def sincronizar_checklist(proyecto):
    proyecto.items_checklist.exclude(sistema__in=proyecto.sistemas).delete()
    for sistema in proyecto.sistemas:
        items_sistema = CHECKLISTS.get(sistema, [])
        proyecto.items_checklist.filter(sistema=sistema).exclude(
            item__in=items_sistema
        ).delete()
        for item in items_sistema:
            ItemChecklistSmartCheck.objects.get_or_create(
                proyecto=proyecto,
                sistema=sistema,
                item=item,
            )


@login_required(login_url="login")
@user_passes_test(puede_ver_smartcheck, login_url="home")
def listar_proyectos(request):
    busqueda = (request.GET.get("busqueda") or "").strip()
    estado = (request.GET.get("estado") or "").strip()
    sistema = (request.GET.get("sistema") or "").strip()
    proyectos = ProyectoSmartCheck.objects.select_related(
        "ejecutivo", "tecnico"
    )
    if busqueda:
        proyectos = proyectos.filter(
            Q(numero__icontains=busqueda)
            | Q(nombre__icontains=busqueda)
            | Q(cliente__icontains=busqueda)
            | Q(ciudad__icontains=busqueda)
            | Q(direccion__icontains=busqueda)
        )
    if estado:
        proyectos = proyectos.filter(estado=estado)
    if sistema:
        proyectos = proyectos.filter(sistemas__icontains=sistema)
    return render(request, "smartcheck/listar.html", {
        "proyectos": proyectos,
        "busqueda": busqueda,
        "estado_filtro": estado,
        "sistema_filtro": sistema,
        "estados": ProyectoSmartCheck.ESTADOS,
        "sistemas": ProyectoSmartCheck.SISTEMAS,
        "puede_gestionar_smartcheck": puede_gestionar_smartcheck(request.user),
    })


@login_required(login_url="login")
@user_passes_test(puede_ver_smartcheck, login_url="home")
def visitas_comerciales_fonel(request, pk=None):
    if request.method == "POST" and not puede_gestionar_smartcheck(request.user):
        messages.error(request, "El perfil Auditor sólo puede consultar visitas comerciales.")
        return redirect("smartcheck_visitas")
    visita = get_object_or_404(VisitaComercialFonel, pk=pk) if pk else None
    form = VisitaComercialFonelForm(request.POST or None, instance=visita)
    if request.method == "POST" and form.is_valid():
        registro = form.save(commit=False)
        if not registro.creado_por_id:
            registro.creado_por = request.user
        registro.save()
        messages.success(
            request,
            "Seguimiento de visita comercial actualizado correctamente."
            if visita else "Visita comercial registrada correctamente.",
        )
        return redirect("smartcheck_visitas")

    busqueda = (request.GET.get("busqueda") or "").strip()
    etapa = (request.GET.get("etapa") or "").strip()
    visitas = VisitaComercialFonel.objects.select_related("ejecutivo")
    if busqueda:
        visitas = visitas.filter(
            Q(cliente__icontains=busqueda)
            | Q(contacto__icontains=busqueda)
            | Q(ciudad__icontains=busqueda)
            | Q(ejecutivo__nombre__icontains=busqueda)
        )
    if etapa:
        visitas = visitas.filter(etapa=etapa)

    return render(request, "smartcheck/visitas_fonel.html", {
        "form": form,
        "visita_editar": visita,
        "visitas": visitas,
        "busqueda": busqueda,
        "etapa_filtro": etapa,
        "etapas": VisitaComercialFonel.ETAPAS,
        "puede_gestionar_smartcheck": puede_gestionar_smartcheck(request.user),
    })


@login_required(login_url="login")
@user_passes_test(puede_gestionar_smartcheck, login_url="home")
@require_POST
def pasar_visita_a_forecast(request, pk):
    visita = get_object_or_404(VisitaComercialFonel, pk=pk)
    if visita.etapa in {"GANADA", "PERDIDA"}:
        messages.error(
            request, "Una oportunidad cerrada no se puede pasar a Forecast."
        )
        return redirect("smartcheck_visitas")
    if visita.etapa != "FORECAST":
        visita.etapa = "FORECAST"
        visita.fecha_forecast = timezone.now()
        visita.pasado_forecast_por = request.user
        visita.save(update_fields=[
            "etapa", "fecha_forecast", "pasado_forecast_por", "actualizado",
        ])
        messages.success(
            request, f"{visita.cliente} pasó a la etapa Forecast."
        )
    return redirect("smartcheck_visitas")


@login_required(login_url="login")
@user_passes_test(puede_gestionar_smartcheck, login_url="home")
@transaction.atomic
def crear_proyecto(request):
    form = ProyectoSmartCheckForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        proyecto = form.save(commit=False)
        proyecto.creado_por = request.user
        proyecto.save()
        sincronizar_checklist(proyecto)
        messages.success(request, "Proyecto comercial creado correctamente.")
        return redirect("smartcheck_listar")
    return render(request, "smartcheck/formulario.html", {
        "form": form,
        "titulo": "Nuevo proyecto comercial",
        "proyecto": None,
        "sensores_catalogo": list(ProductoProyectoComercial.objects.filter(categoria="SENSOR", activo=True).values("id", "nombre", "referencia")),
        "cables_catalogo": list(ProductoProyectoComercial.objects.filter(categoria="CABLE", activo=True).values("id", "nombre", "referencia", "precio", "unidad")),
        "equipos_catalogo": list(ProductoProyectoComercial.objects.filter(categoria__in=["MODULO", "EQUIPO", "ACCESORIO"], activo=True).values("id", "categoria", "nombre", "referencia", "precio", "unidad")),
    })


@login_required(login_url="login")
@user_passes_test(puede_gestionar_smartcheck, login_url="home")
@transaction.atomic
def editar_proyecto(request, pk):
    proyecto = get_object_or_404(ProyectoSmartCheck, pk=pk)
    form = ProyectoSmartCheckForm(request.POST or None, instance=proyecto)
    if request.method == "POST" and form.is_valid():
        proyecto = form.save()
        sincronizar_checklist(proyecto)
        messages.success(request, "Proyecto actualizado correctamente.")
        return redirect("smartcheck_listar")
    return render(request, "smartcheck/formulario.html", {
        "form": form,
        "titulo": f"Editar {proyecto.numero}",
        "proyecto": proyecto,
        "sensores_catalogo": list(ProductoProyectoComercial.objects.filter(categoria="SENSOR", activo=True).values("id", "nombre", "referencia")),
        "cables_catalogo": list(ProductoProyectoComercial.objects.filter(categoria="CABLE", activo=True).values("id", "nombre", "referencia", "precio", "unidad")),
        "equipos_catalogo": list(ProductoProyectoComercial.objects.filter(categoria__in=["MODULO", "EQUIPO", "ACCESORIO"], activo=True).values("id", "categoria", "nombre", "referencia", "precio", "unidad")),
    })


@login_required(login_url="login")
@user_passes_test(puede_ver_smartcheck, login_url="home")
def detalle_proyecto(request, pk):
    proyecto = get_object_or_404(
        ProyectoSmartCheck.objects.select_related("ejecutivo", "tecnico"),
        pk=pk,
    )
    grupos = OrderedDict()
    for item in proyecto.items_checklist.all():
        grupos.setdefault(item.get_sistema_display(), []).append(item)
    datos = proyecto.datos_tecnicos or {}
    etiquetas_dispositivo = {
        "MOVIMIENTO": "Sensor de movimiento",
        "MAGNETICO": "Contacto magnético",
        "PANICO": "Botón de pánico",
        "VIDRIO": "Detector de ruptura de vidrio",
        "HUMO": "Detector de humo",
        "INUNDACION": "Detector de inundación",
        "OTRO_ZONA": "Otro dispositivo de zona",
    }
    ids_catalogo = []
    for dispositivo in datos.get("dispositivos_alarma", []):
        tipo = str(dispositivo.get("tipo") or "")
        if tipo.startswith("CAT-") and tipo[4:].isdigit():
            ids_catalogo.append(int(tipo[4:]))
    for producto in ProductoProyectoComercial.objects.filter(pk__in=ids_catalogo):
        etiquetas_dispositivo[f"CAT-{producto.pk}"] = str(producto)
    areas_alarma = []
    for area in datos.get("areas_alarma", []):
        area = dict(area)
        try:
            area["area_m2"] = round(
                float(area.get("largo") or 0) * float(area.get("ancho") or 0),
                2,
            )
        except (TypeError, ValueError):
            area["area_m2"] = 0
        areas_alarma.append(area)
    dispositivos_alarma = []
    for dispositivo in datos.get("dispositivos_alarma", []):
        dispositivo = dict(dispositivo)
        dispositivo["tipo_display"] = etiquetas_dispositivo.get(
            dispositivo.get("tipo"), dispositivo.get("tipo") or "Dispositivo"
        )
        dispositivos_alarma.append(dispositivo)
    modulos_alarma = []
    for modulo in datos.get("modulos_alarma", []):
        modulo = dict(modulo)
        try:
            modulo["subtotal"] = float(Decimal(str(modulo.get("precio") or 0)) * Decimal(str(modulo.get("cantidad") or 0)))
        except (InvalidOperation, TypeError, ValueError):
            modulo["subtotal"] = 0
        modulos_alarma.append(modulo)
    return render(request, "smartcheck/detalle.html", {
        "proyecto": proyecto,
        "grupos_checklist": grupos.items(),
        "estados_item": ItemChecklistSmartCheck.ESTADOS,
        "datos_tecnicos": datos,
        "areas_alarma": areas_alarma,
        "dispositivos_alarma": dispositivos_alarma,
        "modulos_alarma": modulos_alarma,
        "cotizacion": CotizacionProyectoComercial.objects.filter(proyecto=proyecto).prefetch_related("items").first(),
        "puede_gestionar_smartcheck": puede_gestionar_smartcheck(request.user),
    })


@login_required(login_url="login")
@user_passes_test(puede_gestionar_smartcheck, login_url="home")
@transaction.atomic
def propuesta_final(request, pk):
    proyecto = get_object_or_404(ProyectoSmartCheck, pk=pk)
    cotizacion, _ = CotizacionProyectoComercial.objects.get_or_create(
        proyecto=proyecto,
        defaults={"nombre_propuesta": proyecto.nombre},
    )
    if request.method == "POST":
        cotizacion.nombre_propuesta = (request.POST.get("nombre_propuesta") or proyecto.nombre).strip()[:160]
        cotizacion.kit = KitProyectoComercial.objects.filter(pk=request.POST.get("kit_id") or None, activo=True).first()
        for campo in ["mano_obra", "descuento", "porcentaje_iva"]:
            try:
                valor = Decimal(request.POST.get(campo) or 0)
            except InvalidOperation:
                valor = Decimal("0")
            setattr(cotizacion, campo, max(valor, Decimal("0")))
        cotizacion.observaciones = (request.POST.get("observaciones") or "").strip()
        cotizacion.actualizado_por = request.user
        cotizacion.save()
        try:
            items_recibidos = json.loads(request.POST.get("items_json") or "[]")
        except (TypeError, json.JSONDecodeError):
            items_recibidos = []
        ids = {
            int(item.get("producto_id")) for item in items_recibidos
            if isinstance(item, dict) and str(item.get("producto_id") or "").isdigit()
        }
        productos = {p.pk: p for p in ProductoProyectoComercial.objects.filter(pk__in=ids, activo=True)}
        cotizacion.items.all().delete()
        nuevos = []
        for orden, item in enumerate(items_recibidos[:200], start=1):
            if not isinstance(item, dict) or not str(item.get("producto_id") or "").isdigit():
                continue
            producto = productos.get(int(item["producto_id"]))
            if not producto:
                continue
            try:
                cantidad = max(Decimal(str(item.get("cantidad") or 0)), Decimal("0"))
                precio = max(Decimal(str(item.get("valor_unitario") or producto.precio)), Decimal("0"))
            except InvalidOperation:
                continue
            nuevos.append(ItemCotizacionProyectoComercial(
                cotizacion=cotizacion, producto=producto,
                referencia=producto.referencia, descripcion=producto.nombre,
                cantidad=cantidad, valor_unitario=precio,
                incluido_kit=bool(item.get("incluido_kit")), orden=orden,
            ))
        for item_cotizacion in nuevos:
            item_cotizacion.save()
        proyecto.estado = "PROPUESTA_DISENO"
        proyecto.save(update_fields=["estado", "actualizado"])
        messages.success(request, "Propuesta final guardada correctamente.")
        return redirect("smartcheck_propuesta", pk=proyecto.pk)

    productos = list(ProductoProyectoComercial.objects.filter(activo=True).values(
        "id", "categoria", "nombre", "referencia", "marca", "precio", "unidad"
    ))
    kits = KitProyectoComercial.objects.filter(activo=True).prefetch_related("items__producto")
    kits_json = [{
        "id": kit.pk, "nombre": kit.nombre,
        "items": [{
            "producto_id": item.producto_id, "nombre": item.producto.nombre,
            "referencia": item.producto.referencia, "cantidad": item.cantidad,
            "precio": float(item.producto.precio),
        } for item in kit.items.all()],
    } for kit in kits]
    items_iniciales = [{
        "producto_id": item.producto_id, "descripcion": item.descripcion,
        "referencia": item.referencia, "cantidad": float(item.cantidad),
        "valor_unitario": float(item.valor_unitario), "incluido_kit": item.incluido_kit,
    } for item in cotizacion.items.all()]
    return render(request, "smartcheck/propuesta.html", {
        "proyecto": proyecto, "cotizacion": cotizacion,
        "productos_catalogo": productos, "kits": kits,
        "kits_json": kits_json, "items_iniciales": items_iniciales,
    })


@login_required(login_url="login")
@user_passes_test(puede_gestionar_smartcheck, login_url="home")
@require_POST
@transaction.atomic
def guardar_checklist(request, pk):
    proyecto = get_object_or_404(ProyectoSmartCheck, pk=pk)
    for item in proyecto.items_checklist.all():
        prefijo = f"item_{item.pk}_"
        estado = request.POST.get(f"{prefijo}estado", item.estado)
        if estado not in dict(ItemChecklistSmartCheck.ESTADOS):
            continue
        item.estado = estado
        cantidad = (request.POST.get(f"{prefijo}cantidad") or "").strip()
        try:
            item.cantidad = Decimal(cantidad) if cantidad else None
        except InvalidOperation:
            item.cantidad = None
        item.ubicacion = (
            request.POST.get(f"{prefijo}ubicacion") or ""
        ).strip()[:180]
        item.observacion = (
            request.POST.get(f"{prefijo}observacion") or ""
        ).strip()
        item.actualizado_por = request.user
        item.save()
    messages.success(request, "Lista de chequeo guardada.")
    return redirect("smartcheck_detalle", pk=proyecto.pk)


@login_required(login_url="login")
@user_passes_test(lambda u: u.is_superuser, login_url="home")
@transaction.atomic
def configuracion_catalogo(request):
    producto_editar_id = (request.GET.get("editar") or "").strip()
    producto_editar = (
        ProductoProyectoComercial.objects.filter(pk=producto_editar_id).first()
        if producto_editar_id.isdigit() else None
    )
    form = ProductoProyectoComercialForm(instance=producto_editar)
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion == "guardar_producto":
            producto_id = (request.POST.get("producto_id") or "").strip()
            producto = (
                ProductoProyectoComercial.objects.filter(pk=producto_id).first()
                if producto_id.isdigit() else None
            )
            form = ProductoProyectoComercialForm(request.POST, instance=producto)
            if form.is_valid():
                form.save()
                messages.success(request, "Producto guardado en el catálogo comercial.")
                return redirect("configuracion_catalogo_comercial")
        elif accion == "crear_kit":
            nombre = (request.POST.get("nombre_kit") or "").strip()
            if nombre:
                try:
                    descuento = min(max(Decimal(request.POST.get("porcentaje_descuento") or 0), 0), 100)
                except InvalidOperation:
                    descuento = Decimal("0")
                KitProyectoComercial.objects.create(
                    nombre=nombre,
                    descripcion=(request.POST.get("descripcion_kit") or "").strip(),
                    porcentaje_descuento=descuento,
                )
                messages.success(request, "Kit creado correctamente.")
                return redirect("configuracion_catalogo_comercial")
        elif accion == "actualizar_kit":
            kit = get_object_or_404(KitProyectoComercial, pk=request.POST.get("kit_id"))
            try:
                kit.porcentaje_descuento = min(max(Decimal(request.POST.get("porcentaje_descuento") or 0), 0), 100)
            except InvalidOperation:
                kit.porcentaje_descuento = Decimal("0")
            kit.save(update_fields=["porcentaje_descuento"])
            messages.success(request, "Descuento y valor del kit actualizados.")
            return redirect("configuracion_catalogo_comercial")
        elif accion == "quitar_item_kit":
            item = get_object_or_404(
                ItemKitProyectoComercial,
                pk=request.POST.get("item_id"),
                kit_id=request.POST.get("kit_id"),
            )
            item.delete()
            messages.success(request, "Equipo retirado del kit.")
            return redirect("configuracion_catalogo_comercial")
        elif accion == "agregar_item_kit":
            kit = get_object_or_404(KitProyectoComercial, pk=request.POST.get("kit_id"))
            producto = get_object_or_404(ProductoProyectoComercial, pk=request.POST.get("producto_id"))
            cantidad = max(1, int(request.POST.get("cantidad") or 1))
            item, creado = ItemKitProyectoComercial.objects.get_or_create(kit=kit, producto=producto, defaults={"cantidad": cantidad})
            if not creado:
                item.cantidad = cantidad
                item.save(update_fields=["cantidad"])
            messages.success(request, "Equipo agregado al kit.")
            return redirect("configuracion_catalogo_comercial")
        elif accion == "eliminar_producto":
            producto_id = (request.POST.get("producto_id") or "").strip()
            producto = get_object_or_404(
                ProductoProyectoComercial,
                pk=producto_id if producto_id.isdigit() else None,
            )
            nombre = str(producto)
            ItemKitProyectoComercial.objects.filter(producto=producto).delete()
            producto.delete()
            messages.success(request, f"Producto {nombre} eliminado del catálogo.")
            return redirect("configuracion_catalogo_comercial")
        elif accion == "eliminar_kit":
            kit_id = (request.POST.get("kit_id") or "").strip()
            kit = get_object_or_404(
                KitProyectoComercial,
                pk=kit_id if kit_id.isdigit() else None,
            )
            nombre = kit.nombre
            kit.delete()
            messages.success(request, f"Kit {nombre} eliminado correctamente.")
            return redirect("configuracion_catalogo_comercial")
    return render(request, "smartcheck/configuracion_catalogo.html", {
        "form": form,
        "producto_editar": producto_editar,
        "productos": ProductoProyectoComercial.objects.all(),
        "kits": KitProyectoComercial.objects.prefetch_related("items__producto"),
    })
