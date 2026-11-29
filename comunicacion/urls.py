"""Rutas de comunicación. Viven bajo /app/, así que exigen sesión (cuentas.politica)."""

from django.urls import path

from . import views

urlpatterns = [
    path("proyectos/<int:pk>/equipo/", views.proyecto_equipo, name="proyecto_equipo"),
    path("proyectos/<int:pk>/equipo/mensajes/", views.equipo_mensajes, name="equipo_mensajes"),
    path("proyectos/<int:pk>/equipo/enviar/", views.equipo_enviar, name="equipo_enviar"),
    path("proyectos/<int:pk>/equipo/llamada/", views.equipo_llamada, name="equipo_llamada"),
    path("proyectos/<int:pk>/equipo/llamada/<int:reunion_pk>/terminar/", views.equipo_llamada_finalizar, name="equipo_llamada_finalizar"),
    path("mensajes/", views.bandeja, name="bandeja"),
    path("mensajes/<int:usuario_pk>/", views.conversacion, name="conversacion"),
    path("mensajes/<int:usuario_pk>/nuevos/", views.conversacion_nuevos, name="conversacion_nuevos"),
    path("mensajes/<int:usuario_pk>/llamar/", views.llamada_directa, name="llamada_directa"),
    path("notificaciones/", views.notificaciones, name="notificaciones"),
    path("notificaciones/leer-todas/", views.notificaciones_leer_todas, name="notificaciones_leer_todas"),
    path("notificaciones/<int:pk>/", views.notificacion_abrir, name="notificacion_abrir"),
]
