from datetime import date

from django.db import models
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.utils import timezone


def _restriccion_check_compatible(*, condicion, nombre):
    """Compatibilidad entre Django 4.2 (Render) y Django 6 local."""
    try:
        return models.CheckConstraint(condition=condicion, name=nombre)
    except TypeError:
        return models.CheckConstraint(check=condicion, name=nombre)


class Tecnico(models.Model):
    # ← bien: no se permite null
    nombre = models.CharField(max_length=100, unique=True)
    nombre_zentry_v1 = models.CharField(max_length=150, blank=True, default="")
    nombre_zentry_v2 = models.CharField(max_length=150, blank=True, default="")
    usuario = models.OneToOneField(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="perfil_tecnico",
        help_text="Usuario que ingresará al portal móvil.",
    )
    incluir_indicadores = models.BooleanField(
        default=True,
        help_text="Incluye al técnico en los indicadores de atención y ocupación.",
    )

    def __str__(self):
        return str(self.nombre or "Sin nombre")
    objects = models.Manager()  # ayuda a Pylint


class JornadaLaboralTecnico(models.Model):
    DIAS = [
        (0, "Lunes"), (1, "Martes"), (2, "Miércoles"),
        (3, "Jueves"), (4, "Viernes"), (5, "Sábado"), (6, "Domingo"),
    ]
    TIPOS = [("BASE", "Horario base"), ("DISPONIBLE", "Técnico disponible")]

    tipo = models.CharField(max_length=15, choices=TIPOS, default="BASE")
    vigente_desde = models.DateField(default=date.min)
    vigente_hasta = models.DateField(null=True, blank=True)
    dia_semana = models.PositiveSmallIntegerField(choices=DIAS)
    entrada_1 = models.TimeField(null=True, blank=True)
    salida_1 = models.TimeField(null=True, blank=True)
    entrada_2 = models.TimeField(null=True, blank=True)
    salida_2 = models.TimeField(null=True, blank=True)
    activo = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["tipo", "dia_semana", "vigente_desde"], name="jornada_tecnica_vigencia_unica"
        )]
        ordering = ["tipo", "dia_semana"]

    @property
    def horas_dia(self):
        minutos = 0
        for entrada, salida in ((self.entrada_1, self.salida_1), (self.entrada_2, self.salida_2)):
            if entrada and salida:
                diferencia = (salida.hour * 60 + salida.minute) - (entrada.hour * 60 + entrada.minute)
                minutos += max(0, diferencia)
        return round(minutos / 60, 2)

    @property
    def clave_formulario(self):
        return f"{self.tipo}_{self.dia_semana}"


class DiaNoLaboralTecnico(models.Model):
    fecha = models.DateField(unique=True)
    nombre = models.CharField(max_length=120)

    class Meta:
        ordering = ["-fecha"]

    def __str__(self):
        return f"{self.fecha} - {self.nombre}"


class RotacionTecnicoDisponible(models.Model):
    fecha_sabado = models.DateField(
        unique=True, help_text="Sábado específico asignado al técnico disponible."
    )
    tecnico = models.ForeignKey(
        Tecnico, on_delete=models.CASCADE, related_name="rotaciones_disponible"
    )

    class Meta:
        ordering = ["-fecha_sabado"]


class Ejecutivo(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    usuario = models.OneToOneField(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="perfil_ejecutivo",
        help_text="Usuario que ingresará al portal comercial móvil.",
    )

    def __str__(self):
        return str(self.nombre or "Ejecutivo sin nombre")


class CuadroInsta(models.Model):
    BODEGA = [
        ("SI", "Sí"),
        ("NO", "No"),
    ]

    ESTADO_FACTURACION_CHOICES = [
        ("PENDIENTE", "Pendiente"),
        ("FACTURADO", "Facturado"),
        ("RETENIDO", "Retenido"),
    ]

    # Si PVG a veces viene vacío durante import, permite null/blank.
    # db_index acelera búsquedas/validaciones durante importaciones masivas.
    pvg = models.IntegerField(null=True, blank=True, db_index=True)

    # Fecha: si la fuente no trae fecha, usa un default
    fecha = models.DateTimeField(default=timezone.now)

    # codigo = models.IntegerField(null=True, blank=True, db_index=True)
    codigo = models.CharField(max_length=50, null=True,
                              blank=True, db_index=True)

    cliente = models.CharField(max_length=100, null=True, blank=True)
    ciudad = models.CharField(max_length=30, null=True,
                              blank=True, db_index=True)
    direccion = models.CharField(max_length=100, null=True, blank=True)

    instalacion = models.TextField(null=True, blank=True)
    dias_cotizados = models.IntegerField(null=True, blank=True, default=1)
    cantidad_tecnicos = models.IntegerField(null=True, blank=True)

    en_bodega = models.CharField(
        choices=BODEGA, max_length=2, default="NO", blank=True
    )

    fecha_inicio = models.DateField(null=True, blank=True)
    hora_inicio = models.TimeField(null=True, blank=True, verbose_name="Hora de inicio")
    fecha_terminacion = models.DateField(null=True, blank=True)
    finaliza = models.DateField(null=True, blank=True)

    # VARIABLES DE CALCULO DE INDICADOR

    alistado = models.BooleanField(default=False)
    fecha_alistado = models.DateField(null=True, blank=True)

    facturado = models.BooleanField(default=False)
    estado_facturacion = models.CharField(
        max_length=10,
        choices=ESTADO_FACTURACION_CHOICES,
        default="PENDIENTE",
        db_index=True,
    )
    fecha_facturacion = models.DateField(null=True, blank=True)

    # METODO PARA CALCULAR TIEMPO DE DEMORA EN EL INDICADOR DE FACTURACION

    def save(self, *args, **kwargs):
        anterior = None
        if self.pk:
            anterior = type(self).objects.using(
                kwargs.get("using") or self._state.db
            ).filter(pk=self.pk).values(
                "finaliza", "fecha_alistado", "fecha_facturacion",
                "alistado", "estado_facturacion",
            ).first()
        decisiones = {"FACTURADO", "RETENIDO"}
        if anterior:
            for campo in ("finaliza", "fecha_alistado", "fecha_facturacion"):
                if anterior[campo]:
                    setattr(self, campo, anterior[campo])
        # Si no está legalizado, no puede estar alistado ni facturado
        if self.estado != "LEGALIZADO":
            self.alistado = False
            self.facturado = False
            self.estado_facturacion = "PENDIENTE"

        else:
            # Alistado
            if self.alistado and not self.fecha_alistado and not (anterior and anterior["alistado"]):
                self.fecha_alistado = timezone.localdate()

            if not self.alistado:
                self.facturado = False
                self.estado_facturacion = "PENDIENTE"

            # Facturado solo si ya está alistado
            decision_facturacion = self.estado_facturacion in decisiones

            if (decision_facturacion and self.alistado and not self.fecha_facturacion
                    and not (anterior and anterior["estado_facturacion"] in decisiones)):
                self.fecha_facturacion = timezone.localdate()

            self.facturado = self.estado_facturacion == "FACTURADO"

        super().save(*args, **kwargs)

    @property
    def dias_instalacion(self):
        if self.fecha and self.fecha_inicio:
            return (self.fecha_inicio - self.fecha.date()).days
        return None

    @property
    def dias_para_alistar(self):
        if self.finaliza and self.fecha_alistado:
            return (self.fecha_alistado - self.finaliza).days
        return None

    @property
    def dias_para_facturar(self):
        if self.fecha_alistado and self.fecha_facturacion:
            return (self.fecha_facturacion - self.fecha_alistado).days
        return None

    @property
    def dias_cierre_total(self):
        if self.finaliza and self.fecha_facturacion:
            return (self.fecha_facturacion - self.finaliza).days
        return None

    orden = models.CharField(max_length=50, null=True, blank=True)

    # Relaciones con técnicos (pueden no existir al momento del import)
    tecnico1 = models.ForeignKey(
        'Tecnico', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='cuadroinsta_tecnico1'
    )
    tecnico2 = models.ForeignKey(
        'Tecnico', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='cuadroinsta_tecnico2'
    )

    estado = models.CharField(max_length=50, null=True, blank=True)
    observacion = models.TextField(null=True, blank=True)

    # Relación con Ejecutivo (igual: opcional durante import)
    ejecutivo = models.ForeignKey(
        'Ejecutivo', null=True, blank=True, on_delete=models.SET_NULL
    )

    updated_at = models.DateTimeField(auto_now=True)
    usuario = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL)

    @property
    def bloqueado_por_orden(self):
        return bool(self.orden) and self.estado == "LEGALIZADO"

    @property
    def cerrado_total(self):
        return (
            self.estado_facturacion in {"FACTURADO", "RETENIDO"}
            and self.fecha_facturacion is not None
        )

    def __str__(self):
        cod = self.codigo if self.codigo not in (None, "") else "-"
        cli = self.cliente if self.cliente not in (None, "") else "Sin cliente"
        return f"Instalación #{cod} - {cli}"

    class Meta:
        # Permite repetir PVG si la ciudad es distinta; bloquea solo (pvg, ciudad) iguales
        unique_together = (('pvg', 'ciudad'),)
        # Útil para listados recientes
        ordering = ['-fecha', '-updated_at']

# guarda los registros de importacion de archivos excel


class RegistroImportacion(models.Model):
    nombre_archivo = models.CharField(max_length=255, unique=True)
    fecha_importacion = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(User, on_delete=models.CASCADE)

    def __str__(self):
        return f"{self.nombre_archivo} - {self.fecha_importacion.strftime('%Y-%m-%d %H:%M')}"  # pylint: disable=no-member


# TABLA DE MANTENIMIENTOS EDITADA

class Mantenimiento(models.Model):
    ESTADO_OPERATIVO_CHOICES = [
        ("PENDIENTE", "Pendiente"),
        ("EN_PROCESO", "En proceso"),
        ("PENDIENTE_OMT", "Pendiente OMT"),
        ("FINALIZADO", "Realizado"),
    ]
    # NUEVO: tipo de falla (para el select del template)
    TIPO_SERVICIO_CHOICES = [
        ("MANTENIMIENTO CORRECTIVO", "Mantenimiento correctivo"),
        ("MANTENIMIENTO PREVENTIVO", "Mantenimiento preventivo"),
        ("INSTALACION", "Instalación"),
        ("CCTV", "CCTV"),
        ("OTRO SERVICIO", "Otro servicio"),
    ]

    TIPO_FALLA_CHOICES = [
        ("F.COMUNICACION", "F. Comunicación"),
        ("F.CORRIENTE", "F. Corriente"),
        ("FALLOS EQUIPOS", "Fallos equipos"),
        ("ACTIVACION", "Activación"),
        ("PROGRAMACION", "Programación"),
        ("ACT.DATOS", "Actualización de datos"),
        ("CCTV", "CCTV"),
        ("INSTALACION", "Instalación"),
        ("MANTO PREVENTIVO", "Mantenimiento preventivo"),
        ("OTRO SERVICIO", "Otro servicio"),
        ("OTRO", "Otro"),
    ]

    cliente = models.CharField(max_length=100)
    ciudad = models.CharField(max_length=50, null=True, blank=True)
    direccion = models.CharField(max_length=100)
    novedad = models.TextField(null=True, blank=True)
    observacion = models.TextField(null=True, blank=True)

    # Mejor que sea CharField como en CuadroInsta
    codigo = models.CharField(max_length=50, db_index=True)

    # NUEVO: tipo de falla

    tipo_servicio = models.CharField(
        max_length=30,
        choices=TIPO_SERVICIO_CHOICES,
        default="MANTENIMIENTO CORRECTIVO",
        db_index=True
    )

    tipo_falla = models.CharField(
        max_length=20, choices=TIPO_FALLA_CHOICES, null=True, blank=True
    )

    # CAMBIO: de CharField → ForeignKey
    tecnico = models.ForeignKey(
        "Tecnico", on_delete=models.SET_NULL, null=True, blank=True
    )
    fecha_programada = models.DateField(null=True, blank=True, db_index=True)
    estado_operativo = models.CharField(
        max_length=20,
        choices=ESTADO_OPERATIVO_CHOICES,
        default="PENDIENTE",
        db_index=True,
    )

    archivo = models.FileField(
        upload_to='mantenimientos/',
        null=True,
        blank=True
    )

    pendiente = models.TextField(null=True, blank=True)
    horas = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True)
    hora_entrada = models.TimeField(null=True, blank=True)
    hora_salida = models.TimeField(null=True, blank=True)
    orden = models.CharField(max_length=50, null=True, blank=True)
    fecha_orden = models.DateTimeField(null=True, blank=True)
    orden_registrada_por = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ordenes_mantenimiento_registradas",
    )
    realizado = models.DateField(null=True, blank=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)
    fecha_creacion_servicio = models.DateTimeField(null=True, blank=True, db_index=True)
    creado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)

    numero_ticket = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
        null=True,
        blank=True,
        verbose_name="Ticket"
    )

    estado_ticket = models.CharField(
        max_length=30,
        null=True,
        blank=True,
        db_index=True
    )

    fecha_inicio = models.DateTimeField(
        null=True,
        blank=True
    )

    fecha_fin = models.DateTimeField(
        null=True,
        blank=True
    )

    inicio_tecnico = models.DateTimeField(null=True, blank=True)
    fin_tecnico = models.DateTimeField(null=True, blank=True)

    codigo_acta = models.CharField(
        max_length=50,
        null=True,
        blank=True
    )

    problema_solucionado = models.CharField(
        max_length=10,
        null=True,
        blank=True
    )

    cotizacion = models.CharField(
        max_length=10,
        null=True,
        blank=True
    )

    omt = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    class Meta:
        constraints = [
            _restriccion_check_compatible(
                condicion=(
                    ~models.Q(estado_operativo="EN_PROCESO")
                    | models.Q(tecnico__isnull=False)
                ),
                nombre="mantenimiento_en_proceso_requiere_tecnico",
            ),
        ]

    def clean(self):
        super().clean()
        if self.estado_operativo == "EN_PROCESO" and not self.tecnico_id:
            raise ValidationError({
                "tecnico": "Un mantenimiento en proceso debe tener un técnico asignado."
            })

    @property
    def duracion_servicio(self):
        """Devuelve la duración en formato HH:MM:SS sin cambiar el valor decimal."""
        segundos_totales = None

        if self.inicio_tecnico and self.fin_tecnico:
            segundos = (self.fin_tecnico - self.inicio_tecnico).total_seconds()
            if segundos > 0:
                segundos_totales = round(segundos)
        elif self.estado_operativo != "PENDIENTE":
            return ""
        elif self.fecha_inicio and self.fecha_fin:
            segundos = (self.fecha_fin - self.fecha_inicio).total_seconds()
            if segundos > 0:
                segundos_totales = round(segundos)
        elif self.hora_entrada and self.hora_salida:
            entrada = self.hora_entrada.hour * 60 + self.hora_entrada.minute
            salida = self.hora_salida.hour * 60 + self.hora_salida.minute
            if salida > entrada:
                segundos_totales = (salida - entrada) * 60
        elif self.horas is not None and self.horas > 0:
            segundos_totales = round(float(self.horas) * 3600)

        if segundos_totales is None:
            return ""

        horas, resto = divmod(segundos_totales, 3600)
        minutos, segundos = divmod(resto, 60)
        return f"{horas:02d}:{minutos:02d}:{segundos:02d}"

    @property
    def duracion_validacion_omt(self):
        if not self.fin_tecnico or not self.fecha_orden:
            return ""
        segundos = max(round((self.fecha_orden - self.fin_tecnico).total_seconds()), 0)
        horas, resto = divmod(segundos, 3600)
        minutos, segundos = divmod(resto, 60)
        return f"{horas:02d}:{minutos:02d}:{segundos:02d}"

    def __str__(self):
        return f"{self.fecha_registro.strftime('%Y-%m-%d %H:%M')} - {self.cliente}"

    @property
    def fecha_visible(self):
        return self.fecha_creacion_servicio or self.fecha_registro

    def save(self, *args, **kwargs):
        permitir_estado_manual = kwargs.pop("permitir_estado_manual", False)
        # El cierre manual solo es válido cuando el operador diligenció toda la
        # información. Asignar un técnico o indicar únicamente una fecha no debe
        # marcar el servicio como realizado.
        cierre_operador_completo = all([
            self.orden,
            self.realizado,
            self.hora_entrada,
            self.hora_salida,
            (self.novedad or "").strip(),
        ])
        if cierre_operador_completo and not permitir_estado_manual:
            self.estado_operativo = "FINALIZADO"
        if self.estado_operativo == "EN_PROCESO" and not self.tecnico_id:
            raise ValidationError(
                "Un mantenimiento en proceso debe tener un técnico asignado."
            )
        if self.orden and not self.fecha_orden:
            self.fecha_orden = timezone.now()
        super().save(*args, **kwargs)


class HistorialAsignacionMantenimiento(models.Model):
    mantenimiento = models.ForeignKey(
        Mantenimiento, on_delete=models.CASCADE, related_name="historial_asignaciones"
    )
    tecnico_anterior = models.ForeignKey(
        Tecnico, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="asignaciones_retiradas",
    )
    tecnico_nuevo = models.ForeignKey(
        Tecnico, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="asignaciones_recibidas",
    )
    cambiado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha"]


class NotificacionTecnico(models.Model):
    TIPOS = [
        ("ASIGNACION", "Asignación"),
        ("REASIGNACION", "Reasignación"),
        ("RETIRADO", "Servicio retirado"),
    ]
    tecnico = models.ForeignKey(
        Tecnico, on_delete=models.CASCADE, related_name="notificaciones"
    )
    mantenimiento = models.ForeignKey(
        Mantenimiento, on_delete=models.CASCADE, related_name="notificaciones"
    )
    tipo = models.CharField(max_length=20, choices=TIPOS)
    mensaje = models.CharField(max_length=250)
    leida = models.BooleanField(default=False, db_index=True)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha"]


class CotizacionServicioTecnico(models.Model):
    ESTADOS = [
        ("REGISTRADA", "Registrada"),
        ("PENDIENTE", "Pendiente"),
        ("APROBADA", "Aprobada"),
        ("RECHAZADA", "Rechazada"),
    ]
    MEDIOS_ENVIO = [
        ("CELULAR", "Celular"),
        ("CORREO", "Correo"),
    ]
    ACCIONES_SEGUIMIENTO = [
        ("GESTIONADA", "Volví a gestionar"),
        ("IGNORADA", "Ignorada"),
    ]
    mantenimiento = models.OneToOneField(
        Mantenimiento,
        on_delete=models.CASCADE,
        related_name="cotizacion_tecnica",
        null=True,
        blank=True,
    )
    tecnico = models.ForeignKey(
        Tecnico,
        on_delete=models.SET_NULL,
        null=True,
        related_name="cotizaciones_tecnicas",
    )
    codigo = models.CharField(max_length=50, db_index=True)
    registro = models.CharField(max_length=50, unique=True)
    cliente = models.CharField(max_length=100)
    direccion = models.CharField(max_length=100)
    descripcion = models.TextField()
    fecha_orden = models.DateTimeField(default=timezone.now, db_index=True)
    contacto = models.CharField(max_length=150, blank=True)
    telefono = models.CharField(max_length=50, blank=True)
    omt = models.CharField(max_length=150, blank=True)
    actividad_realizada = models.TextField(blank=True)
    ejecutivo = models.ForeignKey(
        Ejecutivo,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cotizaciones_tecnicas",
    )
    medio_envio = models.CharField(max_length=10, choices=MEDIOS_ENVIO, blank=True)
    dirigida_a = models.CharField(max_length=150, blank=True)
    numero_cotizacion = models.CharField(max_length=80, blank=True, db_index=True)
    numero_pedido = models.CharField(max_length=80, blank=True, db_index=True)
    estado = models.CharField(
        max_length=15, choices=ESTADOS, default="REGISTRADA", db_index=True
    )
    fecha_envio = models.DateTimeField(null=True, blank=True)
    enviado_por = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="cotizaciones_tecnicas_enviadas",
    )
    fecha_gestion = models.DateTimeField(null=True, blank=True)
    nota_rechazo = models.TextField(blank=True)
    accion_seguimiento = models.CharField(
        max_length=12, choices=ACCIONES_SEGUIMIENTO, blank=True
    )
    nota_seguimiento = models.TextField(blank=True)
    fecha_seguimiento = models.DateTimeField(null=True, blank=True)
    soporte = models.FileField(
        upload_to="cotizaciones_tecnicas/%Y/%m/",
        validators=[FileExtensionValidator(["pdf"])],
        blank=True,
    )
    soporte_contenido = models.BinaryField(null=True, blank=True, editable=False)
    soporte_nombre = models.CharField(max_length=255, blank=True)
    creado_por = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="cotizaciones_tecnicas_creadas",
    )
    fecha_registro = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-fecha_registro"]
        verbose_name = "cotización de servicio técnico"
        verbose_name_plural = "cotizaciones de servicios técnicos"

    def __str__(self):
        return f"{self.codigo} - {self.cliente}"


class SeguimientoCotizacionTecnica(models.Model):
    cotizacion = models.ForeignKey(
        CotizacionServicioTecnico,
        on_delete=models.CASCADE,
        related_name="seguimientos",
    )
    numero = models.PositiveIntegerField()
    nota = models.TextField()
    fecha = models.DateTimeField(default=timezone.now, db_index=True)
    usuario = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="seguimientos_cotizaciones_registrados",
    )

    class Meta:
        ordering = ["numero", "fecha"]
        constraints = [
            models.UniqueConstraint(
                fields=["cotizacion", "numero"],
                name="seguimiento_cotizacion_numero_unico",
            )
        ]

    def __str__(self):
        return f"{self.cotizacion} - seguimiento {self.numero}"


class CorteIndicadorCotizacion(models.Model):
    fecha_desde = models.DateField()
    fecha_hasta = models.DateField(unique=True)
    cerrado_en = models.DateTimeField(auto_now_add=True)
    cerrado_por = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="cortes_indicadores_cotizaciones",
    )
    resumen = models.JSONField(default=dict)
    detalle = models.JSONField(default=list)

    class Meta:
        ordering = ["-fecha_hasta", "-pk"]
        verbose_name = "corte de indicador de cotizaciones"
        verbose_name_plural = "cortes de indicadores de cotizaciones"

    def __str__(self):
        return f"Corte {self.fecha_desde:%Y-%m-%d} a {self.fecha_hasta:%Y-%m-%d}"


# MODELO PARA CIUDADES

class Ciudad(models.Model):
    nombre = models.CharField(max_length=50, unique=True)

    class Meta:
        ordering = ['nombre']

    def __str__(self):
        return self.nombre
