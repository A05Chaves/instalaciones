import json
from io import BytesIO
from xml.sax.saxutils import escape

from django.contrib.auth.decorators import login_required
from django.contrib.staticfiles import finders
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from app_instalaciones.models import ActaVideovigilancia, CuadroInsta

CAPTURA = "Actas Videovigilancia"
LEGALIZA = "Legalizar Actas"
EQUIPOS = ("Cámara térmica", "Cámara domo", "Cámara bala", "Cámara PTZ",
           "Switch", "NVR", "Disco duro", "Switch para rack", "Speaker",
           "Caja de conexiones", "Rack", "Cofre para poste", "Multitoma",
           "Conversor de medios", "UPS", "Multitoma PDU", "Otro")
CAMPOS = {
    "orden": "N.º de orden", "cliente": "Razón social", "direccion": "Dirección",
    "pvg": "PVG", "punto": "Sede o punto", "coordenadas": "Coordenadas", "entrega": "Quién entrega",
    "cargo_entrega": "Cargo de quien entrega", "documento_entrega": "Documento de quien entrega",
    "recibe": "Quién recibe", "cargo_recibe": "Cargo de quien recibe",
    "documento_recibe": "Documento de quien recibe", "pruebas": "Pruebas realizadas",
    "pendientes": "Pendientes u observaciones", "materiales": "Materiales sin serial",
}
OBLIGATORIOS = ("orden", "cliente", "direccion", "entrega", "cargo_entrega",
                "documento_entrega", "recibe", "cargo_recibe", "documento_recibe", "pruebas")
EQUIPO_CAMPOS = ("tipo", "referencia", "serial", "serial_interno", "ubicacion", "descripcion")


def rol(user, *nombres):
    return user.is_superuser or user.groups.filter(name__in=nombres).exists()


def instalaciones(user):
    if user.is_superuser:
        return CuadroInsta.objects.all()
    if rol(user, CAPTURA):
        return CuadroInsta.objects.filter(
            Q(tecnico1__usuario=user) | Q(tecnico2__usuario=user)
        )
    return CuadroInsta.objects.none()


def instalaciones_para_acta_nueva(user):
    return instalaciones(user).exclude(
        Q(estado__iexact="LEGALIZADO") | Q(estado__iexact="ANULADO")
    )


def visibles(user):
    qs = ActaVideovigilancia.objects.all()
    if rol(user, LEGALIZA, "Auditor", "Visor"):
        return qs
    return qs.filter(instalacion__in=instalaciones(user)) | borradores_eliminables(user)


def borradores_eliminables(user):
    qs = ActaVideovigilancia.objects.filter(entregada__isnull=True, legalizada__isnull=True)
    return qs if rol(user, "Administrador") else qs.filter(autor=user)


@login_required
@require_POST
@transaction.atomic
def eliminar_borrador(request, pk):
    acta = get_object_or_404(borradores_eliminables(request.user).select_for_update(), pk=pk)
    acta.delete()
    return redirect("actas_entrega")


def firma(trazos):
    if not isinstance(trazos, list) or not 1 <= len(trazos) <= 60:
        return False
    for trazo in trazos:
        if not isinstance(trazo, list) or not 2 <= len(trazo) <= 500:
            return False
        for punto in trazo:
            if not isinstance(punto, list) or len(punto) != 2 or not all(
                type(n) in (int, float) and 0 <= n <= 1 for n in punto
            ):
                return False
    return any(p != t[0] for t in trazos for p in t[1:])


@login_required
def listado(request):
    if not rol(request.user, CAPTURA, LEGALIZA, "Auditor", "Visor", "Administrador"):
        raise PermissionDenied
    estado = request.GET.get("estado", "")
    qs = visibles(request.user)
    if estado == "borrador":
        qs = qs.filter(entregada__isnull=True)
    elif estado == "pendiente":
        qs = qs.filter(entregada__isnull=False, legalizada__isnull=True)
    elif estado == "legalizada":
        qs = qs.filter(legalizada__isnull=False)
    return render(request, "actas/listado.html", {
        "pagina": Paginator(qs, 25).get_page(request.GET.get("pagina")),
        "estado": estado,
        "instalaciones": instalaciones_para_acta_nueva(request.user).order_by("-pk"),
        "captura": rol(request.user, CAPTURA),
        "eliminables": set(borradores_eliminables(request.user).values_list("pk", flat=True)),
    })


@login_required
@require_http_methods(["POST"])
def nueva(request):
    try:
        pk = int(request.POST.get("instalacion", ""))
    except ValueError:
        return HttpResponseBadRequest("Selecciona una instalación válida.")
    instalacion = get_object_or_404(instalaciones_para_acta_nueva(request.user), pk=pk)
    acta, _ = ActaVideovigilancia.objects.get_or_create(
        instalacion=instalacion, autor=request.user, entregada=None,
        defaults={"datos": {
            "orden": instalacion.orden or "", "cliente": instalacion.cliente or "",
            "direccion": instalacion.direccion or "", "pvg": str(instalacion.pvg or ""),
            "entrega": request.user.get_full_name() or request.user.username,
        }},
    )
    return redirect("acta_video", pk=acta.pk)


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def detalle(request, pk):
    qs = visibles(request.user)
    if request.method == "POST":
        qs = qs.select_for_update()
    acta = get_object_or_404(qs, pk=pk)
    editar = not acta.entregada and instalaciones(request.user).filter(pk=acta.instalacion_id).exists()
    legalizar = bool(acta.entregada and not acta.legalizada and rol(request.user, LEGALIZA))
    if request.method == "POST":
        accion = request.POST.get("accion")
        try:
            datos = json.loads(request.POST.get("datos", "{}"))
            if not isinstance(datos, dict):
                raise ValueError
            if accion == "legalizar" and legalizar:
                identidad = {k: str(datos.get(k) or "").strip()[:160] for k in ("nombre", "cargo", "documento")}
                if not all(identidad.values()) or not firma(datos.get("firma")):
                    return HttpResponseBadRequest("Nombre, cargo, documento y firma de legalización son obligatorios.")
                acta.legalizacion = {
                    "firma": datos["firma"], "usuario_id": request.user.pk,
                    **identidad,
                }
                acta.legalizada = timezone.now()
                acta.save(update_fields=["legalizacion", "legalizada"])
            elif editar and accion in ("borrador", "finalizar"):
                limpio = {k: str(datos.get(k) or "").strip()[:2000] for k in CAMPOS}
                filas = datos.get("equipos", [])
                if not isinstance(filas, list) or len(filas) > 200:
                    raise ValueError
                limpio["equipos"] = [
                    {k: str(f.get(k) or "").strip()[:160] for k in EQUIPO_CAMPOS}
                    for f in filas
                ]
                if any(f["tipo"] not in EQUIPOS for f in limpio["equipos"]):
                    raise ValueError
                if accion == "finalizar":
                    series = [[f[k].casefold() for f in limpio["equipos"] if f[k]]
                              for k in ("serial", "serial_interno")]
                    if (not all(limpio[k] for k in OBLIGATORIOS) or not limpio["equipos"]
                            or any(len(set(s)) != len(s) for s in series)
                            or any(not (f["referencia"] and f["ubicacion"] and (f["serial"] or f["descripcion"]))
                                   for f in limpio["equipos"])
                            or not all(firma(datos.get(k)) for k in ("firma_entrega", "firma_recibe"))):
                        return HttpResponseBadRequest("Completa los datos, equipos y firmas. Verifica que los seriales no se repitan.")
                    for k in ("firma_entrega", "firma_recibe"):
                        limpio[k] = datos[k]
                    acta.entregada = timezone.now()
                acta.datos = limpio
                acta.save(update_fields=["datos", "entregada"])
            else:
                return HttpResponseBadRequest("El acta está bloqueada o no tienes permiso para esta acción.")
        except (ValueError, TypeError, AttributeError):
            return HttpResponseBadRequest("Los datos del acta no son válidos.")
        return redirect("acta_video", pk=pk)
    return render(request, "actas/detalle.html", {
        "acta": acta, "editar": editar, "legalizar": legalizar,
        "campos": CAMPOS.items(), "tipos": EQUIPOS, "obligatorios": OBLIGATORIOS,
    })


@login_required
def pdf(request, pk):
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from reportlab.graphics.shapes import Drawing, PolyLine

    acta = get_object_or_404(visibles(request.user), pk=pk)
    estilos = getSampleStyleSheet()
    def par(valor, estilo="BodyText"):
        return Paragraph(escape(str(valor or "—")).replace("\n", "<br/>"), estilos[estilo])

    def tabla(filas, anchos):
        t = Table(filas, colWidths=anchos, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5edf6")),
            ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#a9b7c7")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        return t

    def fecha(valor):
        return timezone.localtime(valor).strftime("%d/%m/%Y %H:%M") if valor else "—"

    logo = finders.find("sesur/img/logosesur.png")
    contenido = ([Image(logo, width=36, height=36, kind="proportional")] if logo else []) + [
        par("Seguridad del Sur Ltda."), par("Acta de entrega · Videovigilancia", "Title"),
        par(f"Acta {acta.pk} · {acta.estado} · Entrega: {fecha(acta.entregada)}"),
        Spacer(1, 8),
        tabla([[par("Dato"), par("Detalle")]] + [
            [par(etiqueta), par(acta.datos.get(k))] for k, etiqueta in CAMPOS.items()
        ], [125, 315]),
        par("Equipos", "Heading2"),
        tabla([[par(x) for x in ("Equipo", "Referencia", "Serial del equipo", "Serial interno", "Ubicación", "Descripción")]] + [
            [par(f.get(k)) for k in EQUIPO_CAMPOS]
            for f in acta.datos.get("equipos", [])
        ], [70, 65, 75, 65, 75, 90]),
    ]
    for etiqueta, nombre, trazos in (
        ("Entrega", acta.datos.get("entrega"), acta.datos.get("firma_entrega")),
        ("Recepción", acta.datos.get("recibe"), acta.datos.get("firma_recibe")),
        ("Legalización", acta.legalizacion.get("nombre"), acta.legalizacion.get("firma")),
    ):
        if trazos:
            contenido.extend([par(etiqueta, "Heading2"), par(nombre)])
            dibujo = Drawing(200, 62)
            for trazo in trazos:
                dibujo.add(PolyLine([(x * 200, (1-y) * 62) for x, y in trazo]))
            contenido.append(dibujo)
            if etiqueta == "Legalización":
                contenido.append(par(f"Cargo: {acta.legalizacion.get('cargo') or '—'} · Documento: {acta.legalizacion.get('documento') or '—'}"))
                contenido.append(par(fecha(acta.legalizada)))
    archivo = BytesIO()
    SimpleDocTemplate(archivo, title="Acta de entrega de videovigilancia").build(contenido)
    archivo.seek(0)
    return FileResponse(archivo, as_attachment=True, filename=f"acta-videovigilancia-{pk}.pdf")
