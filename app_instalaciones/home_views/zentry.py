import re
import unicodedata
from datetime import date, datetime, time, timedelta
from zipfile import BadZipFile

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from app_instalaciones.models import (
    AtencionZentry, DiaNoLaboralTecnico, JornadaLaboralTecnico,
    NovedadZentry, RotacionTecnicoDisponible, Tecnico, TiempoManualZentry,
)

MESES = "ene feb mar abr may jun jul ago sep oct nov dic".split()
COLUMNAS = {
    1: {"cod", "fecha", "tecnico", "inicio", "fin"},
    2: {"id", "tecnico", "fecha inicial", "fecha final"},
}


def normalizar(valor):
    texto = " ".join(str(valor or "").casefold().split())
    return "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))


def fecha_hora(valor):
    if isinstance(valor, datetime):
        return valor
    texto = normalizar(valor)
    try:
        return datetime.fromisoformat(texto)
    except ValueError:
        pass
    m = re.fullmatch(
        r"(\d{1,2}) de ([a-z]+) de (\d{4}),? (\d{1,2}):(\d{2})(?::(\d{2}))?\s*([ap])\.?\s*m\.?",
        texto,
    )
    if not m:
        raise ValueError("Fecha u hora no reconocida.")
    dia, mes, anio, hora, minuto, segundo, periodo = m.groups()
    if not 1 <= int(hora) <= 12:
        raise ValueError("Hora no válida.")
    return datetime(int(anio), MESES.index(mes[:3]) + 1, int(dia),
                    int(hora) % 12 + (12 if periodo == "p" else 0), int(minuto), int(segundo or 0))


def leer_excel(archivo, version):
    libro = load_workbook(archivo, read_only=True, data_only=True)
    try:
        for hoja in libro:
            filas = hoja.values
            encabezados = [normalizar(c) for c in next(filas, ())]
            if COLUMNAS[version].issubset(encabezados):
                break
        else:
            raise ValueError(f"El archivo no tiene las columnas de ZENTRY V{version}.")

        tecnicos = {}
        equivalencias = {}
        for tecnico in Tecnico.objects.all():
            tecnicos.setdefault(normalizar(tecnico.nombre), []).append(tecnico.pk)
            alias = normalizar(getattr(tecnico, f"nombre_zentry_v{version}"))
            if alias:
                equivalencias.setdefault(alias, []).append(tecnico.pk)
        registros, errores = [], []
        for numero, fila in enumerate(filas, 2):
            if not any(c is not None and c != "" for c in fila):
                continue
            datos = dict(zip(encabezados, fila))
            try:
                clave = normalizar(datos["tecnico"])
                coincidencias = equivalencias.get(clave) or tecnicos.get(clave, [])
                if len(coincidencias) != 1:
                    raise ValueError(f"Técnico sin coincidencia única: {datos['tecnico'] or 'vacío'}.")
                if version == 1:
                    registro = datos["cod"]
                    dia = datos["fecha"]
                    dia = dia.date() if isinstance(dia, datetime) else dia
                    if not isinstance(dia, date):
                        dia = parse_date(str(dia or ""))
                    horas = [datos["inicio"], datos["fin"]]
                    if dia is None:
                        raise ValueError("Fecha inválida.")
                    inicio, fin = (datetime.combine(dia, h if isinstance(h, time) else parse_time(str(h or ""))) for h in horas)
                else:
                    registro = datos["id"]
                    inicio, fin = fecha_hora(datos["fecha inicial"]), fecha_hora(datos["fecha final"])
                registro = str(registro if registro is not None else "").strip()
                if not registro or len(registro) > 100 or fin < inicio:
                    raise ValueError("Identificador inválido o fin anterior al inicio.")
                registros.append(AtencionZentry(
                    version=version, registro=registro, tecnico_id=coincidencias[0],
                    inicio=timezone.make_aware(inicio) if timezone.is_naive(inicio) else inicio,
                    fin=timezone.make_aware(fin) if timezone.is_naive(fin) else fin,
                ))
            except (ValueError, TypeError) as exc:
                errores.append(f"Fila {numero}: {exc}")
        return registros, errores
    finally:
        libro.close()


def duracion(segundos):
    horas, resto = divmod(int(segundos), 3600)
    minutos, segundos = divmod(resto, 60)
    return f"{horas}:{minutos:02}:{segundos:02}"


def guardar_novedad(request, accion):
    try:
        if accion == "eliminar_novedad":
            cantidad, _ = NovedadZentry.objects.filter(pk=int(request.POST["novedad_id"])).delete()
            if not cantidad:
                raise ValueError
            messages.success(request, "Novedad eliminada.")
            return
        desde = parse_date(request.POST.get("desde", ""))
        hasta = parse_date(request.POST.get("hasta", ""))
        tecnico = Tecnico.objects.get(pk=request.POST.get("tecnico"))
        motivo = request.POST.get("motivo")
        if not desde or not hasta or desde > hasta or motivo not in dict(NovedadZentry.MOTIVOS):
            raise ValueError
        NovedadZentry.objects.get_or_create(tecnico=tecnico, motivo=motivo, desde=desde, hasta=hasta)
        messages.success(request, "Novedad guardada. La meta del técnico se ajustó para esas fechas.")
    except (ValueError, TypeError, KeyError, Tecnico.DoesNotExist):
        messages.error(request, "No se pudo guardar o eliminar la novedad. Revisa el técnico, el motivo y las fechas.")


def guardar_tiempo_manual(request, mes, fin):
    try:
        dia = parse_date(request.POST.get("fecha", ""))
        tecnico = Tecnico.objects.get(pk=request.POST.get("tecnico"), incluir_indicadores=True)
        nota = request.POST.get("nota", "").strip()
        coincidencia = re.fullmatch(r"(\d{1,2}):([0-5]\d)(?::([0-5]\d))?", request.POST.get("tiempo", "").strip())
        if (not dia or not mes <= dia <= fin or dia.weekday() == 6 or not coincidencia
                or not nota or len(nota) > 1000
                or DiaNoLaboralTecnico.objects.filter(fecha=dia).exists()
                or NovedadZentry.objects.filter(tecnico=tecnico, desde__lte=dia, hasta__gte=dia).exists()):
            raise ValueError
        h, m, s = coincidencia.groups()
        segundos = int(h) * 3600 + int(m) * 60 + int(s or 0)
        if segundos > 86400:
            raise ValueError
        TiempoManualZentry.objects.update_or_create(
            tecnico=tecnico, fecha=dia,
            defaults={"segundos": segundos, "nota": nota, "actualizado_por": request.user},
        )
        messages.success(request, "Tiempo manual y nota guardados.")
    except (ValueError, TypeError, Tecnico.DoesNotExist):
        messages.error(request, "Selecciona un día hábil del mes, escribe un tiempo de 0:00 a 24:00 y agrega una nota.")


def calcular_periodo(mes, fin):
    dias = [mes + timedelta(days=n) for n in range((fin - mes).days + 1)]
    desde_dt = timezone.make_aware(datetime.combine(mes, time.min))
    hasta_dt = timezone.make_aware(datetime.combine(fin + timedelta(days=1), time.min))
    qs = AtencionZentry.objects.filter(inicio__lt=hasta_dt, fin__gte=desde_dt)
    festivos = set(DiaNoLaboralTecnico.objects.filter(fecha__range=(mes, fin)).values_list("fecha", flat=True))
    horarios = {(j.tipo, j.dia_semana): j.horas_dia if j.activo else 0 for j in JornadaLaboralTecnico.objects.all()}
    rotaciones = dict(RotacionTecnicoDisponible.objects.filter(fecha_sabado__range=(mes, fin)).values_list("fecha_sabado", "tecnico_id"))
    novedades = NovedadZentry.objects.filter(desde__lte=fin, hasta__gte=mes).select_related("tecnico")
    ausencias = {}
    for n in novedades:
        for dia in dias:
            if n.desde <= dia <= n.hasta:
                ausencias[(n.tecnico_id, dia)] = n.get_motivo_display()
    efectivos = {}
    for tecnico, inicio, termino in qs.values_list("tecnico_id", "inicio", "fin"):
        for dia in dias:
            if dia.weekday() == 6 or dia in festivos or (tecnico, dia) in ausencias:
                continue
            comienzo = timezone.make_aware(datetime.combine(dia, time.min))
            segundos = (min(termino, comienzo + timedelta(days=1)) - max(inicio, comienzo)).total_seconds()
            if segundos > 0:
                clave = (tecnico, dia)
                efectivos[clave] = efectivos.get(clave, 0) + segundos
    tecnicos = Tecnico.objects.order_by("nombre")
    manuales = {(m.tecnico_id, m.fecha): m for m in TiempoManualZentry.objects.filter(
        fecha__range=(mes, fin),
    ).select_related("actualizado_por")}
    filas, porcentajes = [], []
    porcentajes_diarios = {}
    base = {0: 7.5, 1: 7.5, 2: 7.5, 3: 7.5, 4: 8, 5: 4}
    horas_base = sum(
        horarios.get(("BASE", dia.weekday()), base[dia.weekday()]) * 3600
        for dia in dias if dia.weekday() != 6 and dia not in festivos
    )
    ids = set(qs.values_list("tecnico_id", flat=True))
    ids.update(tecnico_id for tecnico_id, _ in manuales)
    for tecnico in tecnicos.filter(incluir_indicadores=True, pk__in=ids):
        celdas, real, esperado = [], 0, 0
        for dia in dias:
            marca = ("Domingo" if dia.weekday() == 6 else "Festivo" if dia in festivos
                     else ausencias.get((tecnico.pk, dia)))
            if marca:
                celdas.append((marca, True, dia, None, "", "", ""))
                continue
            tipo = "DISPONIBLE" if rotaciones.get(dia) == tecnico.pk else "BASE"
            meta_diaria = round(horarios.get((tipo, dia.weekday()), base[dia.weekday()]) * 3600)
            esperado += meta_diaria
            segundos = efectivos.get((tecnico.pk, dia), 0)
            manual = manuales.get((tecnico.pk, dia))
            total_dia = segundos + (manual.segundos if manual else 0)
            if meta_diaria:
                porcentajes_diarios.setdefault(dia, []).append(total_dia / meta_diaria * 100)
            alerta = ""
            if total_dia > 12 * 3600:
                alerta = "Supera el máximo de 12 horas. Revisa las atenciones de este día."
            elif total_dia > meta_diaria + 3600:
                alerta = f"Supera el horario programado ({duracion(meta_diaria)}) por más de una hora."
            celdas.append((duracion(total_dia), False, dia, manual, duracion(segundos),
                           duracion(manual.segundos) if manual else "", alerta))
            if manual:
                segundos += manual.segundos
            real += segundos
        porcentaje = real / esperado * 100 if esperado else None
        if porcentaje is not None:
            porcentajes.append(porcentaje)
        filas.append((tecnico, celdas, duracion(real), duracion(esperado), porcentaje))
    return filas, porcentajes, porcentajes_diarios, horas_base, novedades, tecnicos


def tablero(request, puede_editar, puede_configurar):
    hoy = timezone.localdate()
    try:
        mes = datetime.strptime(request.GET.get("mes_zentry", ""), "%Y-%m").date()
    except ValueError:
        mes = hoy.replace(day=1)
    siguiente = (mes.replace(day=28) + timedelta(days=4)).replace(day=1)
    fin = min(siguiente - timedelta(days=1), hoy)
    dias = [mes + timedelta(days=n) for n in range((fin - mes).days + 1)]
    tendencia_mensual = request.GET.get("tendencia") == "meses"
    if request.method == "POST":
        accion = request.POST.get("accion")
        if accion in {"v1", "v2"} and puede_editar:
            archivo = request.FILES.get("archivo")
            if not archivo or archivo.size > 10 * 1024 * 1024:
                messages.error(request, "Selecciona un Excel de hasta 10 MB.")
            else:
                try:
                    registros, errores = leer_excel(archivo, int(accion[-1]))
                except (ValueError, OSError, KeyError, TypeError, SyntaxError, BadZipFile, InvalidFileException):
                    messages.error(request, "No se pudo leer el archivo o no coincide con la versión elegida.")
                else:
                    with transaction.atomic():
                        agregados = actualizados = 0
                        for r in registros:
                            anterior = AtencionZentry.objects.select_for_update().filter(
                                version=r.version, registro=r.registro,
                            ).first()
                            if anterior:
                                cambios = [
                                    campo for campo in ("tecnico_id", "inicio", "fin")
                                    if getattr(anterior, campo) != getattr(r, campo)
                                ]
                                if cambios:
                                    for campo in cambios:
                                        setattr(anterior, campo, getattr(r, campo))
                                    anterior.save(update_fields=cambios)
                                    actualizados += 1
                                continue
                            if AtencionZentry.objects.filter(tecnico_id=r.tecnico_id, inicio=r.inicio, fin=r.fin).exclude(version=r.version).exists():
                                continue
                            _, nuevo = AtencionZentry.objects.get_or_create(
                                version=r.version, registro=r.registro,
                                defaults={"tecnico_id": r.tecnico_id, "inicio": r.inicio, "fin": r.fin},
                            )
                            agregados += int(nuevo)
                    resumen = (f"{archivo.name} (V{accion[-1]}): {agregados} nuevas, {actualizados} actualizadas, "
                               f"{len(registros)-agregados-actualizados} repetidas, {len(errores)} filas con errores.")
                    if (agregados or actualizados) and not errores:
                        messages.success(request, resumen)
                    elif not registros:
                        messages.error(request, f"No se importó ninguna atención. {resumen}")
                    else:
                        messages.warning(request, resumen)
                    for error in errores[:10]:
                        messages.warning(request, error)
                    if registros:
                        mes = timezone.localtime(max(r.inicio for r in registros)).date().replace(day=1)
        elif accion == "tiempo_manual" and puede_editar:
            guardar_tiempo_manual(request, mes, fin)
        elif accion in {"novedad", "eliminar_novedad"} and puede_configurar:
            guardar_novedad(request, accion)
        else:
            raise PermissionDenied
        modo = "meses" if tendencia_mensual else "dias"
        return redirect(f"{request.path}?seccion=mantenimientos&fuente=zentry&mes_zentry={mes:%Y-%m}&tendencia={modo}")

    filas, porcentajes, porcentajes_diarios, horas_base, novedades, tecnicos = calcular_periodo(mes, fin)
    promedio = sum(porcentajes) / len(porcentajes) if porcentajes else None
    barras = [(tecnico.nombre, porcentaje, False) for tecnico, _, _, _, porcentaje in filas]
    mejor_porcentaje = max((round(p, 2) for p in porcentajes), default=None)
    mejores_tecnicos = [
        nombre for nombre, porcentaje, _ in barras
        if porcentaje is not None and round(porcentaje, 2) == mejor_porcentaje
    ]
    menor_porcentaje = min((round(p, 2) for p in porcentajes), default=None)
    tecnicos_menor_resultado = [
        nombre for nombre, porcentaje, _ in barras
        if porcentaje is not None and round(porcentaje, 2) == menor_porcentaje
        and menor_porcentaje != mejor_porcentaje
    ]
    if promedio is not None:
        barras.append(("Promedio del equipo", promedio, True))
    tendencia = [(dia.day, sum(valores) / len(valores), 45 + (dia.day - 1) * 30,
                  "", dia.strftime("%d/%m/%Y")) for dia, valores in sorted(porcentajes_diarios.items())]
    if tendencia_mensual:
        tendencia = []
        ultimo_mes = min(mes, hoy.replace(day=1))
        indice_final = ultimo_mes.year * 12 + ultimo_mes.month - 1
        for pos, indice in enumerate(range(indice_final - 11, indice_final + 1)):
            anio, mes_cero = divmod(indice, 12)
            periodo = date(anio, mes_cero + 1, 1)
            cierre = min((periodo.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1), hoy)
            if periodo == mes:
                filas_mes, porcentajes_mes = filas, porcentajes
            else:
                filas_mes, porcentajes_mes, *_ = calcular_periodo(periodo, cierre)
            if not porcentajes_mes:
                continue
            mejor_mes = max(round(p, 2) for p in porcentajes_mes)
            destacados = ", ".join(t.nombre for t, _, _, _, p in filas_mes
                                   if p is not None and round(p, 2) == mejor_mes)
            etiqueta = periodo.strftime("%m/%Y")
            tendencia.append((etiqueta, sum(porcentajes_mes) / len(porcentajes_mes),
                              74 + pos * 75, destacados, etiqueta))
    escala_tendencia = max([100, *(porcentaje for _, porcentaje, _, _, _ in tendencia)])
    puntos_tendencia = [
        (etiqueta, porcentaje, x, 150 - 120 * porcentaje / escala_tendencia, destacado, fecha)
        for etiqueta, porcentaje, x, destacado, fecha in tendencia
    ]
    # Coordenadas SVG: el separador decimal debe ser un punto en cualquier idioma.
    linea_tendencia = " ".join(f"{x},{y:.2f}" for _, _, x, y, _, _ in puntos_tendencia)
    puntos_tendencia = [(etiqueta, porcentaje, x, f"{y:.2f}", destacado, fecha)
                        for etiqueta, porcentaje, x, y, destacado, fecha in puntos_tendencia]
    return render(request, "dashboard/zentry.html", {
        "mes_zentry": f"{mes:%Y-%m}", "dias": dias, "filas": filas,
        "horas_base_mes": duracion(horas_base), "corte_zentry": fin if dias else None,
        "promedio": promedio, "barras_cumplimiento": barras,
        "mejor_porcentaje": mejor_porcentaje, "mejores_tecnicos": mejores_tecnicos,
        "tecnicos_menor_resultado": tecnicos_menor_resultado,
        "puntos_tendencia": puntos_tendencia, "linea_tendencia": linea_tendencia,
        "tendencia_mensual": tendencia_mensual,
        "y_meta_tendencia": f"{150 - 120 * 100 / escala_tendencia:.2f}",
        "escala_cumplimiento": max([100, *porcentajes]),
        "tecnicos": tecnicos, "motivos": NovedadZentry.MOTIVOS, "novedades": novedades,
        "puede_editar": puede_editar, "puede_configurar": puede_configurar,
        "tecnicos_habilitados": tecnicos.filter(incluir_indicadores=True),
    })
