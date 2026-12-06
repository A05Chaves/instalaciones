from django import forms
from datetime import timedelta
from django.utils.timezone import localtime, now
from app_instalaciones.models.cuadroInstalaciones import CuadroInsta, Tecnico, Ejecutivo, Ciudad
from django import forms
from app_instalaciones.models.cuadroInstalaciones import Mantenimiento, Tecnico
from app_instalaciones.models import Mantenimiento, Ciudad
from django.contrib.auth.models import User


class PerfilUsuarioForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]
        labels = {
            "username": "Usuario",
            "first_name": "Nombres",
            "last_name": "Apellidos",
            "email": "Correo electrónico",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            campo.widget.attrs["class"] = "form-control"
        self.fields["username"].help_text = (
            "Este nombre se utiliza para iniciar sesión."
        )


class CuadroInstaForm(forms.ModelForm):
    # Entradas de fecha/fecha-hora
    fecha = forms.DateTimeField(
        widget=forms.DateTimeInput(
            format='%Y-%m-%dT%H:%M',
            attrs={'type': 'datetime-local'}
        ),
        input_formats=['%Y-%m-%dT%H:%M'],
        required=False
    )

    fecha_inicio = forms.DateField(
        widget=forms.DateInput(
            format='%Y-%m-%d',
            attrs={'type': 'date'}
        ),
        input_formats=['%Y-%m-%d'],
        required=False
    )

    fecha_terminacion = forms.DateField(
        widget=forms.DateInput(
            format='%Y-%m-%d',
            attrs={'type': 'date'}
        ),
        input_formats=['%Y-%m-%d'],
        required=False
    )

    hora_inicio = forms.TimeField(
        required=False, widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
    )

    finaliza = forms.DateField(
        widget=forms.DateInput(
            format='%Y-%m-%d',
            attrs={'type': 'date'}
        ),
        input_formats=['%Y-%m-%d'],
        required=False
    )

    # Campos simples
    pvg = forms.IntegerField(label='PVG', initial=0)
    codigo = forms.IntegerField(label='Código', initial=0)
    cliente = forms.CharField(label='Cliente', max_length=100)

    ciudad = forms.ModelChoiceField(
        queryset=Ciudad.objects.none(),
        required=True,
        label='Ciudad'
    )

    direccion = forms.CharField(label='Dirección', max_length=100)
    instalacion = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 2}), required=False)
    dias_cotizados = forms.IntegerField(
        required=False, initial=1,
        help_text="Antes de legalizar, revisa que los días correspondan al tiempo de ejecución.",
    )
    en_bodega = forms.ChoiceField(choices=CuadroInsta.BODEGA, required=False)
    estado = forms.CharField(max_length=50, required=False)
    observacion = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 3}), required=False)

    # Campos FK como ModelChoiceField
    tecnico1 = forms.ModelChoiceField(
        queryset=Tecnico.objects.none(), required=False)  # pylint: disable=no-member
    tecnico2 = forms.ModelChoiceField(
        queryset=Tecnico.objects.none(), required=False)  # pylint: disable=no-member
    ejecutivo = forms.ModelChoiceField(
        queryset=Ejecutivo.objects.none(), required=False)  # pylint: disable=no-member

    class Meta:
        model = CuadroInsta
        fields = [
            'pvg', 'fecha', 'codigo', 'cliente', 'ciudad', 'direccion',
            'instalacion', 'dias_cotizados', 'en_bodega',
            'fecha_inicio', 'hora_inicio', 'fecha_terminacion', 'finaliza', 'orden',
            'tecnico1', 'tecnico2', 'estado', 'observacion', 'ejecutivo'
        ]

    def __init__(self, *args, **kwargs):
        self.modo_import = kwargs.pop('modo_import', False)
        self.user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)

        # VALOR POR DEFECTO EN BODEGA
        if not self.instance or not self.instance.pk:
            self.fields['en_bodega'].initial = "NO"

        # Cargar opciones para FKs
        self.fields['tecnico1'].queryset = Tecnico.objects.all().order_by(
            'nombre')  # pylint: disable=no-member
        self.fields['tecnico2'].queryset = Tecnico.objects.all().order_by(
            'nombre')  # pylint: disable=no-member
        self.fields['ejecutivo'].queryset = Ejecutivo.objects.all().order_by(  # pylint: disable=no-member
            'nombre')  # pylint: disable=no-member

        self.fields['tecnico1'].label_from_instance = lambda obj: obj.nombre
        self.fields['tecnico2'].label_from_instance = lambda obj: obj.nombre
        self.fields['ejecutivo'].label_from_instance = lambda obj: obj.nombre

        self.fields['ciudad'].queryset = Ciudad.objects.all().order_by(
            'nombre')
        self.fields['ciudad'].label_from_instance = lambda obj: obj.nombre

        if self.instance and self.instance.pk and self.instance.ciudad:
            ciudad_obj = Ciudad.objects.filter(
                nombre__iexact=self.instance.ciudad.strip()
            ).first()

            if ciudad_obj:
                self.initial['ciudad'] = ciudad_obj.pk

        # Deshabilitar en edición (disabled no envía el valor en POST)
        if self.instance and self.instance.pk:
            readonly_fields = ['pvg', 'codigo', 'cliente',
                               'fecha']
            for field in readonly_fields:
                self.fields[field].disabled = True
                self.fields[field].widget.attrs.update(
                    {'class': 'form-control bg-light text-muted'})

        disabled_fields = ['fecha_terminacion', 'finaliza', 'estado']
        for field in disabled_fields:
            if self.modo_import and field != 'estado':
                continue
            self.fields[field].disabled = True
            self.fields[field].widget.attrs.update(
                {'class': 'form-control bg-light text-muted'})

        self.fields['orden'].widget.attrs.update({
            'placeholder': 'Para anular escriba ANULADO',
            'class': 'form-control text-muted'
        })

        # PERMISOS DE EDICIÓN POR ROL
        if self.instance and self.instance.pk and self.user:

            es_admin = (
                self.user.is_superuser
                or self.user.groups.filter(name='Administrador').exists()
                or self.user.groups.filter(name='Coordinador').exists()
            )

            es_programador = self.user.groups.filter(
                name='Programador').exists()
            es_almacen = self.user.groups.filter(name='Almacen').exists()
            es_facturacion = self.user.groups.filter(
                name='Facturacion').exists()

            if self.instance.cerrado_total and not es_admin:
                for field in self.fields:
                    self.fields[field].disabled = True

            elif es_admin:
                pass

            elif es_almacen:
                campos_almacen = ['en_bodega', 'observacion']
                if self.instance.orden:
                    campos_almacen = ['observacion']
                for field in self.fields:
                    if self.instance.alistado or field not in campos_almacen:
                        self.fields[field].disabled = True
                self.fields['observacion'].initial = ''
                self.fields['observacion'].widget.attrs['placeholder'] = (
                    'Agregar una nota nueva; el historial anterior se conservará'
                )

            elif es_facturacion:
                for field in self.fields:
                    if field != 'observacion':
                        self.fields[field].disabled = True
                self.fields['observacion'].initial = ''
                self.fields['observacion'].widget.attrs['placeholder'] = (
                    'Agregar una nota nueva; el historial anterior se conservará'
                )

            elif es_programador:
                if self.instance.bloqueado_por_orden or self.instance.alistado:
                    for field in self.fields:
                        if field != 'observacion':
                            self.fields[field].disabled = True

        else:
            if self.instance and self.instance.cerrado_total:
                for field in self.fields:
                    self.fields[field].disabled = True

            elif self.instance and (
                self.instance.bloqueado_por_orden or self.instance.alistado
            ):
                for field in self.fields:
                    if field != 'observacion':
                        self.fields[field].disabled = True

    def clean(self):
        cleaned_data = super().clean()

        tecnico1 = cleaned_data.get('tecnico1')
        tecnico2 = cleaned_data.get('tecnico2')
        fecha_inicio = cleaned_data.get('fecha_inicio')
        if not self.modo_import and not self.fields['hora_inicio'].disabled:
            if not fecha_inicio:
                cleaned_data['hora_inicio'] = None
            elif not cleaned_data.get('hora_inicio') and fecha_inicio != self.instance.fecha_inicio:
                cleaned_data['hora_inicio'] = localtime().time().replace(second=0, microsecond=0)
        dias_cotizados = cleaned_data.get('dias_cotizados')
        estado_importado = getattr(self, "estado_importado", "")
        legalizado_excel = self.modo_import and (
            estado_importado == "LEGALIZADO"
            or (not estado_importado and orden and orden.strip().lower() != "anulado")
        )
        if (not self.modo_import or legalizado_excel) and dias_cotizados is None and 'dias_cotizados' not in self.errors:
            dias_cotizados = cleaned_data['dias_cotizados'] = 1
        orden = cleaned_data.get('orden')

        # Restaurar fecha original si viene vacía en edición
        if self.instance and self.instance.pk:
            if not cleaned_data.get('fecha') and self.instance.fecha:
                cleaned_data['fecha'] = self.instance.fecha
        else:
            if not cleaned_data.get('fecha'):
                if self.modo_import:
                    self.add_error(
                        'fecha',
                        "La columna 'Ingreso' (fecha y hora) es obligatoria en la importación."
                    )
                else:
                    cleaned_data['fecha'] = now()

        # Validación duplicado por PVG + Ciudad
        pvg = cleaned_data.get('pvg')
        ciudad_obj = cleaned_data.get('ciudad')
        ciudad = ciudad_obj.nombre if ciudad_obj else None
        cleaned_data['ciudad'] = ciudad

        if pvg is not None and ciudad:
            qs = CuadroInsta.objects.filter(
                pvg=pvg,
                ciudad__iexact=ciudad.strip()
            )

            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)

            if qs.exists():
                self.add_error(
                    'pvg',
                    'Ya existe una instalación con este PVG en esta ciudad.'
                )

        # Restaurar orden solo si viene vacía y ya existía
        if self.instance and self.instance.pk:
            if not cleaned_data.get('orden') and self.instance.orden:
                cleaned_data['orden'] = self.instance.orden

        # Técnicos diferentes
        if tecnico1 and tecnico2 and tecnico1 == tecnico2:
            raise forms.ValidationError(
                "Los técnicos asignados deben ser diferentes."
            )

        # Calcular fecha de terminación
        if not self.modo_import and fecha_inicio and dias_cotizados is not None:
            cleaned_data['fecha_terminacion'] = fecha_inicio + \
                timedelta(days=dias_cotizados)

        # Calcular cantidad automática de técnicos
        cantidad = 0

        if tecnico1:
            cantidad += 1

        if tecnico2:
            cantidad += 1

        cleaned_data['cantidad_tecnicos'] = cantidad

        # Estados
        if orden and str(orden).strip().lower() == "anulado":
            cleaned_data['estado'] = "ANULADO"
            if not self.modo_import:
                cleaned_data['finaliza'] = None
            return cleaned_data

        if legalizado_excel:
            fecha_legalizacion = cleaned_data.get('finaliza')
            if fecha_legalizacion:
                if not cleaned_data.get('fecha_terminacion'):
                    cleaned_data['fecha_terminacion'] = fecha_legalizacion
                if not fecha_inicio:
                    cleaned_data['fecha_inicio'] = fecha_legalizacion - timedelta(days=1)
            elif fecha_inicio and dias_cotizados is not None and not cleaned_data.get('fecha_terminacion'):
                cleaned_data['fecha_terminacion'] = fecha_inicio + timedelta(days=dias_cotizados)
            cleaned_data['estado'] = "LEGALIZADO"
            cleaned_data['en_bodega'] = "SI"
        elif orden:
            cerrando = (
                not self.instance.pk
                or self.instance.estado != "LEGALIZADO"
                or orden != self.instance.orden
            )
            if cerrando:
                if not fecha_inicio and not self.modo_import:
                    self.add_error(
                        'fecha_inicio',
                        "Ingresa una fecha de inicio antes de cerrar la orden y revisa que los días correspondan al tiempo de ejecución.",
                    )
                    return cleaned_data
                cleaned_data['en_bodega'] = "SI"
            cleaned_data['estado'] = "LEGALIZADO"
            if cerrando and not self.modo_import and not cleaned_data.get('finaliza') and self.instance.estado != "LEGALIZADO":
                cleaned_data['finaliza'] = now().date()
        elif fecha_inicio:
            cleaned_data['estado'] = "PROGRAMADO"
        else:
            cleaned_data['estado'] = "PENDIENTE"

        return cleaned_data

    def save(self, commit=True):
        instancia = super().save(commit=False)

        ciudad = self.cleaned_data.get('ciudad')
        if ciudad:
            instancia.ciudad = ciudad

        cantidad = 0

        if instancia.tecnico1:
            cantidad += 1

        if instancia.tecnico2:
            cantidad += 1

        instancia.cantidad_tecnicos = cantidad

        if commit:
            instancia.save()

        return instancia

    def clean_pvg(self):
        # Aquí deja sólo reglas de formato/rango si quieres
        pvg = self.cleaned_data['pvg']
        # if pvg <= 0:
        #     raise forms.ValidationError("El PVG debe ser un número positivo.")
        return pvg


# Subir información de instalaciones con Excel


class ExcelUploadForm(forms.Form):
    archivo_excel = forms.FileField(label="Selecciona un archivo Excel")


# Formulario para mantenimiento

class MantenimientoForm(forms.ModelForm):

    ciudad = forms.ChoiceField(
        required=False,
        label="Ciudad"
    )

    class Meta:
        model = Mantenimiento
        fields = [
            'tipo_servicio',
            'tipo_falla',
            'cliente',
            'ciudad',
            'direccion',
            'codigo',
            'novedad',
            'observacion',
            'tecnico',
            'fecha_programada',
            'archivo',
            'pendiente',
            'horas',
            'hora_entrada',
            'hora_salida',
            'orden',
            'realizado',
        ]

    def __init__(self, *args, **kwargs):
        self.validar_reglas_negocio = kwargs.pop("validar_reglas_negocio", True)
        super().__init__(*args, **kwargs)

        opciones_ciudad = [
            (c.nombre, c.nombre)
            for c in Ciudad.objects.all().order_by('nombre')
        ]
        ciudad_actual = self.instance.ciudad if self.instance and self.instance.pk else ""
        if ciudad_actual and ciudad_actual not in {valor for valor, _ in opciones_ciudad}:
            opciones_ciudad.append((ciudad_actual, ciudad_actual))
        self.fields['ciudad'].choices = [
            ("", "Seleccione ciudad")
        ] + opciones_ciudad

        if self.instance and self.instance.pk:
            self.initial["ciudad"] = self.instance.ciudad

        for field in self.fields:
            self.fields[field].widget.attrs.update({
                'class': 'form-control form-control-sm',

            })

        self.fields['tipo_servicio'].widget.attrs.update({
            'class': 'form-select form-select-sm',

        })

        self.fields['tipo_falla'].widget.attrs.update({
            'class': 'form-select form-select-sm',

        })

        self.fields['tecnico'].widget.attrs.update({
            'class': 'form-select form-select-sm',

        })
        self.fields['ciudad'].widget.attrs.update({
            'class': 'form-select form-select-sm',
        })
        self.fields['fecha_programada'].widget = forms.DateInput(
            attrs={'class': 'form-control form-control-sm', 'type': 'date'}
        )

        self.fields['horas'].widget.attrs.update({
            'readonly': True,
            'class': 'form-control form-control-sm bg-light text-muted',

        })

        campos_no_obligatorios = [
            'hora_entrada',
            'hora_salida',
            'horas',
            'orden',
            'realizado',
            'novedad',
            'observacion',
            'pendiente',
            'archivo',
            'tecnico',
            'tipo_falla',
            'fecha_programada',
        ]

        for campo in campos_no_obligatorios:
            self.fields[campo].required = False

        self.fields['tipo_servicio'].initial = "MANTENIMIENTO CORRECTIVO"

        for campo in ['novedad', 'observacion', 'pendiente']:
            self.fields[campo].widget.attrs.update({
                'rows': 2,
                'style': 'height: 70px; resize: vertical;'
            })

    def clean(self):
        cleaned_data = super().clean()
        if not self.validar_reglas_negocio:
            return cleaned_data

        tipo_servicio = cleaned_data.get('tipo_servicio')
        tipo_falla = cleaned_data.get('tipo_falla')

        if tipo_servicio == "MANTENIMIENTO CORRECTIVO" and not tipo_falla:
            self.add_error(
                'tipo_falla',
                'Debe seleccionar un tipo de falla para mantenimiento correctivo.'
            )

        if tipo_servicio != "MANTENIMIENTO CORRECTIVO":
            cleaned_data['tipo_falla'] = None

        return cleaned_data
