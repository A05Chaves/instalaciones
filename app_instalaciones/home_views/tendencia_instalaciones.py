from calendar import monthrange
from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from app_instalaciones.models import CuadroInsta


def resultado_eficiencia(ingreso, inicio, hora, desde, ahora):
    previo = timezone.localtime(ingreso).date() < desde
    instante = timezone.make_aware(datetime.combine(inicio, hora or time(8))) if inicio else None
    if not instante or instante > ahora:
        return (None if previo else 0), instante, "Sin inicio registrado"
    if previo:
        return 2, instante, "Cumple (ingreso anterior al corte)"
    if inicio < desde:
        return 2, instante, "Cumple (inicio anterior al corte)"
    if instante < ingreso:
        return 2, instante, "Cumple (inicio anterior al ingreso)"
    if instante - ingreso <= timedelta(hours=192):
        return 2, instante, "Cumple ≤ 192 h"
    return 1, instante, "Fuera de meta (> 192 h)"


def serie_mensual(hasta, ahora, ciudades=(), eficiencia=False):
    hoy = timezone.localtime(ahora).date()
    ultimo = min(hasta, hoy)
    indice_final = ultimo.year * 12 + ultimo.month - 1
    registros = CuadroInsta.objects.filter(pvg__isnull=False).exclude(
        estado__iexact="ANULADO"
    ).order_by()
    if eficiencia:
        registros = registros.filter(ciudad__iexact="PASTO")
    elif ciudades:
        registros = registros.filter(ciudad__in=ciudades)
    if not eficiencia:
        meses = {}
        for pvg, ingreso, inicio in registros.filter(fecha__date__lte=hoy).values_list(
            "pvg", "fecha", "fecha_inicio"
        ).iterator():
            fecha_ingreso = timezone.localtime(ingreso).date()
            mes = fecha_ingreso.replace(day=1)
            cierre = min(mes.replace(day=monthrange(mes.year, mes.month)[1]), hoy)
            ingresados, ejecutados = meses.setdefault(mes, (set(), set()))
            ingresados.add(pvg)
            if inicio and inicio <= cierre:
                ejecutados.add(pvg)
        return preparar_grafica([
            (mes.strftime("%m/%Y"), 60 + pos * 76, round(len(ejecutados) / len(ingresados) * 100, 2))
            for pos, (mes, (ingresados, ejecutados)) in enumerate(sorted(meses.items()))
        ])
    valores = []
    for posicion, indice in enumerate(range(max(12, indice_final - 11), indice_final + 1)):
        anio, mes = divmod(indice, 12)
        desde = date(anio, mes + 1, 1)
        cierre = min((desde.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1), hoy)
        cohorte = registros.filter(
            Q(fecha__date__range=(desde, cierre))
            | Q(fecha__date__lt=desde, fecha_inicio__range=(desde, cierre))
        )
        resultados = {}
        for pvg, ingreso, inicio, hora in cohorte.values_list("pvg", "fecha", "fecha_inicio", "hora_inicio"):
            resultado, _, _ = resultado_eficiencia(ingreso, inicio, hora, desde, ahora)
            if resultado is not None:
                resultados[pvg] = max(resultado, resultados.get(pvg, 0))
        total = len(resultados)
        cumplen = sum(v == 2 for v in resultados.values())
        if total:
            valores.append((desde.strftime("%m/%Y"), 60 + posicion * 76, round(cumplen / total * 100, 2)))
    return preparar_grafica(valores)


def preparar_grafica(valores):
    ancho = max(960, max((x for _, x, _ in valores), default=0) + 50)
    puntos = [(etiqueta, x, f"{145 - porcentaje * 1.12:.2f}", porcentaje)
              for etiqueta, x, porcentaje in valores]
    return {"puntos": puntos, "linea": " ".join(f"{x},{y}" for _, x, y, _ in puntos),
            "ancho": ancho, "fin_eje": ancho - 20}
