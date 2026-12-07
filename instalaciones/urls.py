
from django.contrib import admin
from django.urls import path
from app_instalaciones.home_views import smartcheck_views, views, user_views
from app_instalaciones.home_views import actas
from app_instalaciones.home_views import salidas
from django.contrib.auth import views as auth_views
from django.contrib.auth.views import LogoutView


urlpatterns = [
    path('indicadores/salidas-no-conformes/configuracion/', salidas.configuracion, name='configuracion_salidas_no_conformes'),
    path('mantenimientos/<int:pk>/salida-no-conforme/', salidas.revisar, name='revisar_salida_no_conforme'),
    path('operacion/actas/', actas.listado, name='actas_entrega'),
    path('operacion/actas/video/nueva/', actas.nueva, name='acta_video_nueva'),
    path('operacion/actas/video/<int:pk>/', actas.detalle, name='acta_video'),
    path('operacion/actas/video/<int:pk>/pdf/', actas.pdf, name='acta_video_pdf'),
    path('operacion/actas/video/<int:pk>/eliminar/', actas.eliminar_borrador, name='acta_video_eliminar'),
    path('admin/', admin.site.urls),
    path('', views.home, name='home'),
    path('registro_inst/', views.registro_inst, name='registro_inst'),
    path('login/', user_views.login, name='login'),
    path('registrate/', user_views.registrate, name='registrate'),
    path('lista_instalaciones/', views.lista_instalaciones,
         name='lista_instalaciones'),

    path('instalacion/editar/<int:id>/',
         views.editar_instalacion, name='editar_instalacion'),
    path('instalacion/eliminar/<int:id>/',
         views.eliminar_instalacion, name='eliminar_instalacion'),

    path('password_reset/', auth_views.PasswordResetView.as_view(
        template_name='users/password_reset.html'), name='password_reset'),
    path('password_reset/done/', auth_views.PasswordResetDoneView.as_view(
        template_name='users/password_reset_done.html'), name='password_reset_done'),
    path('reset/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(
        template_name='users/password_reset_confirm.html'), name='password_reset_confirm'),
    path('reset/done/', auth_views.PasswordResetCompleteView.as_view(
        template_name='users/password_reset_complete.html'), name='password_reset_complete'),
    path('logout/', LogoutView.as_view(next_page='login'), name='logout'),
    path('mi-perfil/', user_views.mi_perfil, name='mi_perfil'),
    path(
        'cambiar-contrasena/',
        auth_views.PasswordChangeView.as_view(
            template_name='users/cambiar_contrasena.html',
            success_url='/cambiar-contrasena/completado/',
        ),
        name='cambiar_contrasena',
    ),
    path(
        'cambiar-contrasena/completado/',
        auth_views.PasswordChangeDoneView.as_view(
            template_name='users/cambiar_contrasena_completado.html',
        ),
        name='cambiar_contrasena_completado',
    ),
    path('api/sesion/renovar/', user_views.renovar_sesion,
         name='renovar_sesion'),
    path('importar-excel/', views.importar_excel, name='importar_excel'),
    path('exportar_excel/', views.exportar_excel, name='exportar_excel'),

    path('mantenimientos/', user_views.listar_mantenimientos,
         name='listar_mantenimientos'),
    path('smartcheck/', smartcheck_views.listar_proyectos,
         name='smartcheck_listar'),
    path('comercial/app/', smartcheck_views.portal_comercial,
         name='portal_comercial'),
    path(
        'comercial/app/<int:pk>/gestion/',
        smartcheck_views.registrar_gestion_comercial,
        name='registrar_gestion_comercial',
    ),
    path('smartcheck/nuevo/', smartcheck_views.crear_proyecto,
         name='smartcheck_crear'),
    path(
        'smartcheck/visitas-comerciales/',
        smartcheck_views.visitas_comerciales_fonel,
        name='smartcheck_visitas',
    ),
    path(
        'smartcheck/visitas-comerciales/<int:pk>/editar/',
        smartcheck_views.visitas_comerciales_fonel,
        name='smartcheck_visita_editar',
    ),
    path(
        'smartcheck/visitas-comerciales/<int:pk>/forecast/',
        smartcheck_views.pasar_visita_a_forecast,
        name='smartcheck_visita_forecast',
    ),
    path('smartcheck/<int:pk>/', smartcheck_views.detalle_proyecto,
         name='smartcheck_detalle'),
    path('smartcheck/<int:pk>/editar/', smartcheck_views.editar_proyecto,
         name='smartcheck_editar'),
    path('smartcheck/<int:pk>/checklist/', smartcheck_views.guardar_checklist,
         name='smartcheck_guardar_checklist'),
    path('smartcheck/<int:pk>/propuesta/', smartcheck_views.propuesta_final,
         name='smartcheck_propuesta'),
    path('configuracion/proyectos-comerciales/', smartcheck_views.configuracion_catalogo,
         name='configuracion_catalogo_comercial'),
    path('tecnico/servicios/', user_views.portal_tecnico, name='portal_tecnico'),
    path('api/tecnico/servicios/', user_views.api_servicios_tecnico, name='api_servicios_tecnico'),
    path(
        'api/tecnico/servicios/<int:pk>/cotizar/',
        user_views.registrar_cotizacion_tecnico,
        name='registrar_cotizacion_tecnico',
    ),
    path('api/tecnico/notificaciones/leidas/', user_views.leer_notificaciones_tecnico, name='leer_notificaciones_tecnico'),
    path('manifest.webmanifest', user_views.manifiesto_tecnico, name='manifiesto_tecnico'),
    path('service-worker.js', user_views.service_worker_tecnico, name='service_worker_tecnico'),
    path('api/instalacion-por-codigo/', user_views.buscar_instalacion_por_codigo,
         name='buscar_instalacion_por_codigo'),

    # NUEVAS rutas para la columna Acción
    path('mantenimientos/<int:pk>/actualizar/',
         user_views.mantenimiento_actualizar,
         name='mantenimiento_actualizar'),
    path('mantenimientos/<int:pk>/orden-omt/',
         user_views.registrar_orden_omt,
         name='registrar_orden_omt'),
    path('mantenimientos/<int:pk>/eliminar/',
         user_views.mantenimiento_eliminar,
         name='mantenimiento_eliminar'),
    path('mantenimientos/<int:pk>/subir-archivo/',
         user_views.mantenimiento_subir_archivo,
         name='mantenimiento_subir_archivo'),
    path(
        'cotizaciones/',
        user_views.listar_cotizaciones_tecnicas,
        name='listar_cotizaciones_tecnicas',
    ),
    path(
        'cotizaciones/nueva/',
        user_views.crear_cotizacion_tecnica_manual,
        name='crear_cotizacion_tecnica_manual',
    ),
    path(
        'cotizaciones/indicadores/',
        user_views.indicadores_cotizaciones,
        name='indicadores_cotizaciones',
    ),
    path(
        'cotizaciones/indicadores/finalizar-corte/',
        user_views.finalizar_corte_cotizaciones,
        name='finalizar_corte_cotizaciones',
    ),
    path(
        'api/cotizaciones/buscar-cliente/',
        user_views.buscar_cliente_mantenimiento,
        name='buscar_cliente_mantenimiento',
    ),
    path(
        'cotizaciones/importar-visita/',
        user_views.importar_cotizacion_visita_pdf,
        name='importar_cotizacion_visita_pdf',
    ),
    path(
        'cotizaciones/<int:pk>/soporte/',
        user_views.descargar_soporte_cotizacion,
        name='descargar_soporte_cotizacion',
    ),
    path(
        'cotizaciones/exportar-excel/',
        user_views.exportar_cotizaciones_excel,
        name='exportar_cotizaciones_excel',
    ),
    path(
        'cotizaciones/<int:pk>/gestionar/',
        user_views.gestionar_cotizacion_tecnica,
        name='gestionar_cotizacion_tecnica',
    ),
    path(
        'instalacion/<int:id>/facturar/',
        user_views.facturar_instalacion,
        name='facturar_instalacion'
    ),
    path('dashboard/', user_views.dashboard_instalaciones,
         name='dashboard_instalaciones'),
    path(
        'instalacion/<int:id>/alistar/',
        user_views.alistar_instalacion,
        name='alistar_instalacion'
    ),
    path(
        'configuracion/usuarios/',
        user_views.configuracion_usuarios,
        name='configuracion_usuarios'
    ),
    path(
        'configuracion/horarios-tecnicos/',
        user_views.configuracion_horarios_tecnicos,
        name='configuracion_horarios_tecnicos'
    ),
    path(
        'configuracion/movimientos/',
        user_views.registro_movimientos,
        name='registro_movimientos'
    ),
    path(
        'mantenimientos/exportar/',
        user_views.exportar_mantenimientos,
        name='exportar_mantenimientos'
    ),

    # path(
    #   'mantenimientos/importar/',
    #   user_views.importar_mantenimientos,
    #   name='importar_mantenimientos'
    # ),

    path(
        'mantenimientos/importar-pdf/',
        user_views.importar_mantenimientos_pdf,
        name='importar_mantenimientos_pdf'
    ),

    path(
        'mantenimientos/importar-pdf/confirmar/',
        user_views.confirmar_importar_mantenimientos_pdf,
        name='confirmar_importar_mantenimientos_pdf'
    ),
]
