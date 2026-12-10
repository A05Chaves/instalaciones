from app_instalaciones.models import JornadaLaboralTecnico


def cargar_jornadas(hasta):
    por_dia = {}
    for jornada in JornadaLaboralTecnico.objects.filter(vigente_desde__lte=hasta).order_by("-vigente_desde"):
        por_dia.setdefault((jornada.tipo, jornada.dia_semana), []).append(jornada)
    return por_dia


def jornada_en_fecha(jornadas, tipo, dia, fecha):
    jornada = siguiente_jornada(jornadas, tipo, dia, fecha)
    if jornada and (jornada.vigente_hasta is None or fecha <= jornada.vigente_hasta):
        return jornada
    return None


def siguiente_jornada(jornadas, tipo, dia, fecha):
    return next((j for j in jornadas.get((tipo, dia), ()) if j.vigente_desde <= fecha), None)
