"""Tablero Kanban al estilo Jira / GitHub Projects.

* Columnas por estado con límites WIP (trabajo en curso) y suma de puntos.
* Tarjetas con tipo, clave (#12), etiquetas, prioridad, responsable, fecha,
  avance de la lista de verificación, comentarios y bandera de bloqueo.
* Arrastrar para cambiar de columna y también para reordenar dentro de ella.
* Creación rápida por columna, filtros y detalle de cada tarea con comentarios.
"""

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from . import actividad
from .forms import ChecklistForm, ComentarioTareaForm, EtiquetaForm, LimitesWipForm, TareaRapidaForm
from .models import ElementoChecklist, Etiqueta, Tarea
from .views import _proyecto

ICONOS_TIPO = {
    Tarea.Tipo.TAREA: "bi-check2-square",
    Tarea.Tipo.HISTORIA: "bi-bookmark-star",
    Tarea.Tipo.ERROR: "bi-bug",
    Tarea.Tipo.MEJORA: "bi-lightning-charge",
}
MAX_ORDEN = 500  # tarjetas que se aceptan en una sola petición de reordenar


def _tareas_tablero(proyecto):
    return (proyecto.tareas.select_related("asignado_a").prefetch_related("etiquetas")
            .annotate(num_comentarios=Count("comentarios", distinct=True),
                      checklist_total=Count("checklist", distinct=True),
                      checklist_hechos=Count("checklist", filter=Q(checklist__hecho=True), distinct=True))
            .order_by("orden", "pk"))


@login_required
@ensure_csrf_cookie
def proyecto_tablero(request, pk):
    proyecto, permisos = _proyecto(request, pk)
    por_estado = {estado: [] for estado in Tarea.Estado.values}
    for tarea in _tareas_tablero(proyecto):
        tarea.icono_tipo = ICONOS_TIPO.get(tarea.tipo, "bi-check2-square")
        por_estado[tarea.estado].append(tarea)
    columnas = []
    for estado, etiqueta in Tarea.Estado.choices:
        tareas = por_estado[estado]
        limite = proyecto.limite_wip(estado)
        columnas.append({
            "estado": estado, "etiqueta": etiqueta, "tareas": tareas, "limite": limite,
            "excedido": bool(limite and len(tareas) > limite),
            "puntos": sum(t.estimacion or 0 for t in tareas),
        })
    return render(request, "dashboard/proyectos/tablero.html", {
        "proyecto": proyecto, "permisos": permisos, "columnas": columnas,
        "estados": Tarea.Estado.choices, "prioridades": Tarea.Prioridad.choices, "tipos": Tarea.Tipo.choices,
        "etiquetas": proyecto.etiquetas.all(), "personas": proyecto.personas().order_by("first_name"),
        "form_etiqueta": EtiquetaForm(proyecto=proyecto), "form_wip": LimitesWipForm(proyecto=proyecto),
        "colores": Etiqueta.Color.choices,
    })


@login_required
@require_POST
def tarea_mover(request, pk, tarea_pk):
    """Cambia la columna de una tarea y, si llega `orden`, el orden de esa columna.

    Cuerpo JSON: {"estado": "en_progreso", "orden": [ids de la columna destino, de arriba a abajo]}
    """
    proyecto, _ = _proyecto(request, pk, "tareas")
    try:
        datos = json.loads(request.body)
        estado = datos.get("estado")
        orden = datos.get("orden")
    except (json.JSONDecodeError, AttributeError, UnicodeDecodeError):
        return HttpResponseBadRequest("JSON inválido")
    if estado not in Tarea.Estado.values:
        return HttpResponseBadRequest("Estado inválido")
    if orden is not None and (not isinstance(orden, list) or len(orden) > MAX_ORDEN
                              or not all(isinstance(i, int) and not isinstance(i, bool) for i in orden)):
        return HttpResponseBadRequest("Orden inválido")
    tarea = get_object_or_404(Tarea, pk=tarea_pk, proyecto=proyecto)
    anterior = tarea.estado
    with transaction.atomic():
        tarea.estado = estado
        campos = ["estado", "fecha_completada"]
        if orden is None and anterior != estado:
            tarea.orden = actividad.siguiente_orden(proyecto, estado)
            campos.append("orden")
        tarea.save(update_fields=campos)
        if orden:
            # Solo se reordenan tarjetas de este proyecto que estén en la columna destino.
            validas = set(proyecto.tareas.filter(pk__in=orden, estado=estado).values_list("pk", flat=True))
            posicion = 0
            for tarea_id in orden:
                if tarea_id in validas:
                    posicion += 1
                    Tarea.objects.filter(pk=tarea_id).update(orden=posicion)
                    validas.discard(tarea_id)
    actividad.cambio_de_estado(tarea, request.user, anterior)
    return JsonResponse({"ok": True, "estado": tarea.estado, "progreso": proyecto.progreso})


@login_required
@require_POST
def tarea_rapida(request, pk):
    proyecto, _ = _proyecto(request, pk, "tareas")
    form = TareaRapidaForm(request.POST)
    if form.is_valid():
        estado = form.cleaned_data["estado"]
        tarea = Tarea.objects.create(proyecto=proyecto, titulo=form.cleaned_data["titulo"], estado=estado,
                                     creado_por=request.user, orden=actividad.siguiente_orden(proyecto, estado))
        actividad.tarea_creada(tarea, request.user)
        messages.success(request, f"Tarea {tarea.clave} creada.")
    else:
        messages.error(request, "Escribe un título para la tarea.")
    return redirect("proyecto_tablero", pk=pk)


def _tarea_visible(request, pk):
    """La tarea y los permisos de su proyecto (basta con poder ver el proyecto)."""
    tarea = get_object_or_404(Tarea.objects.select_related("proyecto", "asignado_a", "creado_por"), pk=pk)
    proyecto, permisos = _proyecto(request, tarea.proyecto_id)
    return tarea, proyecto, permisos


@login_required
def tarea_detalle(request, pk):
    tarea, proyecto, permisos = _tarea_visible(request, pk)
    checklist = list(tarea.checklist.all())
    return render(request, "dashboard/tareas/detalle.html", {
        "tarea": tarea, "proyecto": proyecto, "permisos": permisos,
        "icono_tipo": ICONOS_TIPO.get(tarea.tipo, "bi-check2-square"),
        "checklist": checklist, "checklist_hechos": sum(1 for c in checklist if c.hecho),
        "comentarios": tarea.comentarios.select_related("autor"),
        "historial": tarea.actividad.select_related("usuario")[:15],
        "form_comentario": ComentarioTareaForm(), "estados": Tarea.Estado.choices,
    })


@login_required
@require_POST
def comentario_crear(request, pk):
    """Cualquiera que vea el proyecto puede comentar (como en un issue de GitHub)."""
    tarea, proyecto, permisos = _tarea_visible(request, pk)
    form = ComentarioTareaForm(request.POST)
    if form.is_valid():
        comentario = tarea.comentarios.create(autor=request.user, contenido=form.cleaned_data["contenido"])
        actividad.comentario_creado(comentario, request.user)
        messages.success(request, "Comentario publicado.")
    else:
        messages.error(request, "El comentario no puede estar vacío.")
    return redirect("tarea_detalle", pk=pk)


@login_required
@require_POST
def comentario_eliminar(request, pk, comentario_pk):
    tarea, proyecto, permisos = _tarea_visible(request, pk)
    comentario = get_object_or_404(tarea.comentarios, pk=comentario_pk)
    if comentario.autor_id != request.user.pk and "miembros" not in permisos:
        raise PermissionDenied("Solo el autor o el líder pueden borrar este comentario.")
    comentario.delete()
    messages.success(request, "Comentario eliminado.")
    return redirect("tarea_detalle", pk=pk)


def _tarea_editable(request, pk):
    tarea = get_object_or_404(Tarea.objects.select_related("proyecto"), pk=pk)
    _proyecto(request, tarea.proyecto_id, "tareas")
    return tarea


@login_required
@require_POST
def checklist_agregar(request, pk):
    tarea = _tarea_editable(request, pk)
    form = ChecklistForm(request.POST)
    if form.is_valid():
        orden = tarea.checklist.count() + 1
        tarea.checklist.create(texto=form.cleaned_data["texto"], orden=orden)
    else:
        messages.error(request, "Escribe la subtarea.")
    return redirect("tarea_detalle", pk=pk)


@login_required
@require_POST
def checklist_alternar(request, pk, item_pk):
    tarea = _tarea_editable(request, pk)
    item = get_object_or_404(ElementoChecklist, pk=item_pk, tarea=tarea)
    item.hecho = not item.hecho
    item.save(update_fields=["hecho"])
    if request.headers.get("Accept") == "application/json":
        hechos = tarea.checklist.filter(hecho=True).count()
        return JsonResponse({"ok": True, "hecho": item.hecho, "hechos": hechos, "total": tarea.checklist.count()})
    return redirect("tarea_detalle", pk=pk)


@login_required
@require_POST
def checklist_eliminar(request, pk, item_pk):
    tarea = _tarea_editable(request, pk)
    get_object_or_404(ElementoChecklist, pk=item_pk, tarea=tarea).delete()
    return redirect("tarea_detalle", pk=pk)


@login_required
@require_POST
def etiqueta_crear(request, pk):
    proyecto, _ = _proyecto(request, pk, "tareas")
    form = EtiquetaForm(request.POST, proyecto=proyecto)
    if form.is_valid():
        etiqueta = form.save(commit=False)
        etiqueta.proyecto = proyecto
        etiqueta.save()
        messages.success(request, f"Etiqueta «{etiqueta}» creada.")
    else:
        messages.error(request, " ".join(e for errores in form.errors.values() for e in errores))
    return redirect("proyecto_tablero", pk=pk)


@login_required
@require_POST
def etiqueta_eliminar(request, pk, etiqueta_pk):
    proyecto, _ = _proyecto(request, pk, "tareas")
    etiqueta = get_object_or_404(Etiqueta, pk=etiqueta_pk, proyecto=proyecto)
    etiqueta.delete()
    messages.success(request, f"Etiqueta «{etiqueta}» eliminada.")
    return redirect("proyecto_tablero", pk=pk)


@login_required
@require_POST
def limites_wip(request, pk):
    """Solo el líder define los límites de trabajo en curso."""
    proyecto, permisos = _proyecto(request, pk)
    if "miembros" not in permisos:
        raise PermissionDenied("Solo el líder puede cambiar los límites del tablero.")
    form = LimitesWipForm(request.POST, proyecto=proyecto)
    if form.is_valid():
        proyecto.limites_wip = form.limites()
        proyecto.save(update_fields=["limites_wip"])
        messages.success(request, "Límites del tablero actualizados.")
    else:
        messages.error(request, "Los límites deben ser números entre 0 y 99.")
    return redirect("proyecto_tablero", pk=pk)
