"""Efectos secundarios del trabajo en tareas: historial, notificaciones y orden en el tablero.

Las vistas llaman estas funciones después de guardar, así el historial y los avisos
se comportan igual se cree la tarea desde el formulario, el tablero o una columna.
"""

from django.db.models import Max
from django.urls import reverse

from comunicacion.models import Notificacion

from .models import ActividadProyecto, Tarea


def siguiente_orden(proyecto, estado):
    """Posición al final de la columna: las tarjetas nuevas quedan abajo."""
    ultimo = proyecto.tareas.filter(estado=estado).aggregate(m=Max("orden"))["m"]
    return (ultimo or 0) + 1


def url_tarea(tarea):
    return reverse("tarea_detalle", args=[tarea.pk])


def tarea_creada(tarea, quien):
    ActividadProyecto.registrar(tarea.proyecto, quien, ActividadProyecto.Tipo.TAREA_CREADA,
                                f"{quien} creó {tarea.clave} «{tarea.titulo}»", tarea)
    if tarea.asignado_a_id:
        notificar_asignacion(tarea, quien)


def notificar_asignacion(tarea, quien):
    """Avisa a la persona responsable, salvo que se haya asignado a sí misma."""
    Notificacion.avisar([tarea.asignado_a], Notificacion.Tipo.ASIGNACION,
                        f"{quien} te asignó {tarea.clave} «{tarea.titulo}» en {tarea.proyecto}",
                        url_tarea(tarea), excepto=quien)


def tarea_editada(tarea, quien, estado_anterior, asignado_anterior):
    if estado_anterior != tarea.estado:
        cambio_de_estado(tarea, quien, estado_anterior)
    if tarea.asignado_a_id and tarea.asignado_a_id != asignado_anterior:
        notificar_asignacion(tarea, quien)


def cambio_de_estado(tarea, quien, estado_anterior):
    if estado_anterior == tarea.estado:
        return
    if tarea.estado == Tarea.Estado.HECHA:
        tipo, texto = ActividadProyecto.Tipo.TAREA_COMPLETADA, f"{quien} completó {tarea.clave} «{tarea.titulo}»"
    else:
        tipo = ActividadProyecto.Tipo.TAREA_MOVIDA
        texto = f"{quien} movió {tarea.clave} «{tarea.titulo}» a {tarea.get_estado_display()}"
    ActividadProyecto.registrar(tarea.proyecto, quien, tipo, texto, tarea)


def comentario_creado(comentario, quien):
    tarea = comentario.tarea
    ActividadProyecto.registrar(tarea.proyecto, quien, ActividadProyecto.Tipo.COMENTARIO,
                                f"{quien} comentó en {tarea.clave} «{tarea.titulo}»", tarea)
    interesados = {u.pk: u for u in (tarea.asignado_a, tarea.creado_por) if u is not None}
    Notificacion.avisar(interesados.values(), Notificacion.Tipo.COMENTARIO,
                        f"{quien} comentó en {tarea.clave} «{tarea.titulo}»", url_tarea(tarea), excepto=quien)
