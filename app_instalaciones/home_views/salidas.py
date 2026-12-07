from datetime import datetime, time, timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_http_methods

from app_instalaciones.models import Ciudad, DecisionSalidaNoConforme, Mantenimiento, ReglaSalidaNoConforme


class ReglaForm(forms.ModelForm):
    ciudades = forms.MultipleChoiceField(
        required=False, label="Ciudades", widget=forms.CheckboxSelectMultiple,
        help_text="Marca una o varias ciudades que compartan este plazo. Si no marcas ninguna, la regla es general.",
    )
    tipo_falla = forms.ChoiceField(
        choices=[("", "Manual / cualquier tipo"), *Mantenimiento.TIPO_FALLA_CHOICES],
        required=False, label="Tipo de falla",
    )
    plazo_horas = forms.DecimalField(
        required=False, min_value=0.01, max_digits=8, decimal_places=2,
        label="Plazo de atención (horas)",
        help_text="Cuenta desde la creación del ticket, o su registro en la tabla si falta el dato original. Si fue antes de las 8:00 a. m., empieza a contar a las 8:00 a. m. de ese mismo día. Se mide hasta el inicio de la atención, o hasta ahora si sigue pendiente. Déjalo vacío para no evaluar la demora.",
    )
    dias_reincidencia = forms.IntegerField(
        required=False, min_value=1, max_value=36500,
        label="Ventana de reincidencia (días)",
        help_text="Busca hacia atrás desde la fecha y hora de creación de la nueva falla (o de registro en la tabla si falta la de creación). Cada día equivale a 24 horas. Busca un cierre anterior del mismo tipo de falla, cliente y sede. Una coincidencia queda por verificar. Déjalo vacío para no buscar reincidencias.",
    )

    class Meta:
        model = ReglaSalidaNoConforme
        fields = ["nombre", "tipo_falla", "ciudades", "criterio", "plazo_horas", "accion_demora",
                  "dias_reincidencia", "activa"]
        widgets = {"criterio": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, ciudades=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.auto_id = f"id_snc_{self.instance.pk or 'nueva'}_%s"
        self.fields["ciudades"].choices = [(c, c) for c in ciudades]
        for campo in self.fields.values():
            if isinstance(campo.widget, forms.CheckboxSelectMultiple):
                campo.widget.attrs["class"] = "form-check-input me-1"
                continue
            campo.widget.attrs["class"] = (
                "form-check-input" if isinstance(campo.widget, forms.CheckboxInput)
                else "form-select" if isinstance(campo.widget, forms.Select) else "form-control"
            )

    def clean(self):
        datos = super().clean()
        if not datos.get("tipo_falla") and (datos.get("plazo_horas") or datos.get("dias_reincidencia")):
            raise ValidationError("Para evaluar plazo o reincidencia automáticamente, selecciona un tipo de falla.")
        ciudades = {c.strip().casefold() for c in datos.get("ciudades", [])}
        tipo_falla = datos.get("tipo_falla")
        if ciudades and tipo_falla and datos.get("activa"):
            for otra in ReglaSalidaNoConforme.objects.filter(activa=True, tipo_falla=tipo_falla).exclude(pk=self.instance.pk):
                if ciudades & ciudades_regla(otra):
                    self.add_error("ciudades", f"Una de estas ciudades ya tiene una regla activa para este tipo de falla: {otra.nombre}.")
                    break
        return datos


def configurar_permitido(user):
    return user.is_superuser or user.groups.filter(name="Administrador").exists()


def fecha_ingreso(m):
    return m.fecha_creacion_servicio or m.fecha_registro


def ciudades_regla(regla):
    return {c.strip().casefold() for c in regla.ciudades if c.strip()}


def reglas_por_ciudad(m, reglas):
    ciudad = (m.ciudad or "").strip().casefold()
    aplicables = [(r, ciudades_regla(r)) for r in reglas]
    especificas = {r.tipo_falla for r, grupo in aplicables if ciudad in grupo}
    return [r for r, grupo in aplicables if ciudad in grupo or (not grupo and r.tipo_falla not in especificas)]


def inicio_plazo(m):
    ingreso = timezone.localtime(fecha_ingreso(m))
    return max(ingreso, ingreso.replace(hour=8, minute=0, second=0, microsecond=0))


def evaluar(m, reglas, ahora=None):
    ahora = ahora or timezone.now()
    decision = getattr(m, "decision_snc", None)
    if decision:
        return decision.get_estado_display(), decision.evidencia
    if (m.estado_ticket or "").strip().upper() in {"ANULADO", "ANULADA", "CANCELADO", "CANCELADA"}:
        return "", []
    estado, motivos = "", []
    for regla in reglas_por_ciudad(m, reglas):
        if not regla.tipo_falla or regla.tipo_falla != m.tipo_falla:
            continue
        if regla.plazo_horas and regla.accion_demora != "NO_MARCAR":
            ingreso = inicio_plazo(m)
            inicio = m.inicio_tecnico or m.fecha_inicio
            if not inicio and m.realizado and m.hora_entrada:
                inicio = timezone.make_aware(datetime.combine(m.realizado, m.hora_entrada))
            if inicio or not (m.realizado or m.fin_tecnico or m.estado_operativo in {"FINALIZADO", "PENDIENTE_OMT"}):
                if (inicio or ahora) - ingreso > timedelta(hours=float(regla.plazo_horas)):
                    if regla.accion_demora == "CONFIRMAR":
                        estado = "Confirmada"
                    elif not estado:
                        estado = "Por verificar"
                    motivos.append(f"{regla.nombre}: plazo de atención superado ({regla.plazo_horas:g} h desde {ingreso:%d/%m/%Y %H:%M}).")
        if regla.dias_reincidencia and m.codigo and m.direccion:
            ingreso = fecha_ingreso(m)
            anterior = Mantenimiento.objects.filter(
                codigo=m.codigo, direccion__iexact=m.direccion, ciudad=m.ciudad,
                tipo_falla=m.tipo_falla, fin_tecnico__lt=ingreso,
                fin_tecnico__gte=ingreso - timedelta(days=regla.dias_reincidencia),
            ).exclude(pk=m.pk).exclude(
                estado_ticket__in=["ANULADO", "ANULADA", "CANCELADO", "CANCELADA"],
            ).order_by("-fin_tecnico").values_list("numero_ticket", flat=True).first()
            if anterior:
                estado = estado or "Por verificar"
                motivos.append(f"{regla.nombre}: posible reincidencia en {regla.dias_reincidencia} días (ticket {anterior}).")
    return estado, motivos


@login_required
@require_http_methods(["GET", "POST"])
def configuracion(request):
    if not configurar_permitido(request.user):
        raise PermissionDenied
    ciudades = sorted({
        c.strip() for c in [
            *Ciudad.objects.values_list("nombre", flat=True),
            *Mantenimiento.objects.order_by().values_list("ciudad", flat=True).distinct(),
            *(c for grupo in ReglaSalidaNoConforme.objects.order_by().values_list("ciudades", flat=True) for c in grupo),
        ] if c and c.strip() and len(c.strip()) <= 50
    }, key=str.casefold)
    formulario = ReglaForm(ciudades=ciudades)
    editada = None
    origen = None
    copiar = request.GET.get("copiar", "")
    if request.method == "GET" and copiar.isdecimal():
        origen = get_object_or_404(ReglaSalidaNoConforme, pk=copiar)
        formulario = ReglaForm(ciudades=ciudades, initial={
            "tipo_falla": origen.tipo_falla,
            "criterio": origen.criterio,
            "accion_demora": origen.accion_demora,
            "dias_reincidencia": origen.dias_reincidencia,
            "activa": True,
        })
    if request.method == "POST":
        regla_id = request.POST.get("regla", "")
        if regla_id and not regla_id.isdecimal():
            raise PermissionDenied
        editada = get_object_or_404(ReglaSalidaNoConforme, pk=regla_id) if regla_id else None
        formulario = ReglaForm(request.POST, instance=editada, ciudades=ciudades)
        if formulario.is_valid():
            formulario.save()
            messages.success(request, "Regla de salidas no conformes guardada.")
            return redirect("configuracion_salidas_no_conformes")
    reglas = [(r, formulario if editada == r else ReglaForm(instance=r, ciudades=ciudades))
              for r in ReglaSalidaNoConforme.objects.all()]
    return render(request, "dashboard/configuracion_salidas.html", {
        "reglas": reglas, "nueva": ReglaForm(ciudades=ciudades) if editada else formulario, "editada": editada,
        "origen": origen,
    })


@login_required
@require_http_methods(["GET", "POST"])
def revisar(request, pk):
    from app_instalaciones.home_views.user_views import puede_gestionar_mantenimientos, es_auditor
    editar = puede_gestionar_mantenimientos(request.user)
    if not (editar or es_auditor(request.user)):
        raise PermissionDenied
    m = get_object_or_404(Mantenimiento.objects.select_related("decision_snc__regla"), pk=pk)
    reglas = list(ReglaSalidaNoConforme.objects.filter(activa=True))
    estado, motivos = evaluar(m, reglas)
    aplicables = [r for r in reglas_por_ciudad(m, reglas) if not r.tipo_falla or r.tipo_falla == m.tipo_falla]
    if request.method == "POST":
        if not editar:
            raise PermissionDenied
        nota = request.POST.get("nota", "").strip()
        decision = request.POST.get("estado")
        regla_id = request.POST.get("regla", "")
        regla = next((r for r in aplicables if str(r.pk) == regla_id), None)
        if not nota or len(nota) > 2000 or decision not in dict(DecisionSalidaNoConforme.ESTADOS) or not regla:
            messages.error(request, "Selecciona un criterio y una decisión, y escribe una nota de hasta 2.000 caracteres.")
        else:
            DecisionSalidaNoConforme.objects.update_or_create(mantenimiento=m, defaults={
                "regla": regla, "estado": decision, "nota": nota,
                "evidencia": motivos or [regla.nombre], "usuario": request.user,
            })
            messages.success(request, "Decisión guardada.")
            return redirect("revisar_salida_no_conforme", pk=pk)
    return render(request, "dashboard/revisar_salida.html", {
        "m": m, "estado": estado, "motivos": motivos, "reglas": aplicables, "editar": editar,
    })


def indicador(request):
    hoy = timezone.localdate()
    def fecha(nombre, respaldo):
        try:
            return parse_date(request.GET.get(nombre, "")) or respaldo
        except ValueError:
            return respaldo
    desde, hasta = sorted((fecha("desde_snc", hoy.replace(day=1)), fecha("hasta_snc", hoy)))
    reglas = list(ReglaSalidaNoConforme.objects.filter(activa=True))
    casos = []
    conteos = {"Confirmada": 0, "Por verificar": 0, "Descartada": 0}
    total = 0
    consulta = Mantenimiento.objects.select_related("decision_snc").annotate(
        ingreso_snc=Coalesce("fecha_creacion_servicio", "fecha_registro"),
    ).filter(ingreso_snc__date__range=(desde, hasta)).order_by("-ingreso_snc", "-pk")
    opciones_ciudad = Mantenimiento.objects.exclude(ciudad__isnull=True).exclude(ciudad="").order_by(
        "ciudad"
    ).values_list("ciudad", flat=True).distinct()
    ciudades = [c for c in request.GET.getlist("ciudad_snc") if c]
    if ciudades:
        consulta = consulta.filter(ciudad__in=ciudades)
    filtros = request.GET.copy()
    filtros.pop("pagina_snc", None)
    estado_filtro = request.GET.get("estado_snc", "")
    if estado_filtro not in conteos:
        estado_filtro = ""
    filtros_estado = filtros.copy()
    filtros_estado.pop("estado_snc", None)
    ahora = timezone.now()
    for m in consulta.iterator():
        if (m.estado_ticket or "").strip().upper() in {"ANULADO", "ANULADA", "CANCELADO", "CANCELADA"}:
            continue
        total += 1
        estado, motivos = evaluar(m, reglas, ahora)
        if estado:
            conteos[estado] += 1
            if not estado_filtro or estado == estado_filtro:
                casos.append((m, estado, motivos))
    tarjetas = []
    for estado, cantidad in conteos.items():
        parametros = filtros_estado.copy()
        parametros["estado_snc"] = estado
        tarjetas.append((estado, cantidad, parametros.urlencode()))
    return render(request, "dashboard/salidas_no_conformes.html", {
        "desde": desde, "hasta": hasta, "total": total, "conteos": conteos.items(),
        "tarjetas": tarjetas, "estado_filtro": estado_filtro, "filtros_sin_estado": filtros_estado.urlencode(),
        "porcentaje": 100 * conteos["Confirmada"] / total if total else None,
        "pagina": Paginator(casos, 25).get_page(request.GET.get("pagina_snc")),
        "opciones_ciudad": opciones_ciudad, "ciudades": ciudades, "filtros_snc": filtros.urlencode(),
        "puede_configurar": configurar_permitido(request.user),
    })
