"""Calendarios: el de cada proyecto y el personal («Mi calendario»).

En la cuadrícula mensual se ven juntos los eventos, las fechas límite de las
tareas y las videollamadas del equipo. Ambos se pueden exportar a .ics.
"""

from datetime import datetime, time, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from comunicacion.models import EventoCalendario, Notificacion, Reunion
from comunicacion.videollamadas import nueva_sala

from . import calendario
from .forms import EventoForm, NotaCalendarioForm
from .models import ActividadProyecto, Evento, Proyecto, Tarea
from .views import _proyecto

FILTROS = {"todo": "Todo", "eventos": "Solo eventos", "tareas": "Solo tareas", "mias": "Mis tareas"}


def _url_tarea(tarea):
    return reverse("tarea_detalle", args=[tarea.pk])


def _eventos_en_rango(eventos, desde, hasta):
    inicio, fin = calendario.limites_datetime(desde, hasta)
    return eventos.filter(inicia_en__lt=fin).filter(Q(termina_en__gte=inicio) | Q(termina_en__isnull=True, inicia_en__gte=inicio))


def _navegacion(primero, url_base):
    return {
        "mes_nombre": calendario.nombre_mes(primero),
        "mes_anterior": f"{url_base}?mes={calendario.mes_vecino(primero, -1):%Y-%m}",
        "mes_siguiente": f"{url_base}?mes={calendario.mes_vecino(primero, 1):%Y-%m}",
        "mes_actual": url_base,
        "mes_param": f"{primero:%Y-%m}",
        "dias_semana": calendario.DIAS_SEMANA,
    }


def _form_con_fecha(request):
    """?fecha=2026-12-03 deja el formulario listo para ese día a las 9:00."""
    fecha = parse_date(request.GET.get("fecha") or "") if len(request.GET.get("fecha") or "") == 10 else None
    if not fecha:
        return EventoForm()
    return EventoForm(initial={"inicia_en": datetime.combine(fecha, time(9, 0)), "termina_en": datetime.combine(fecha, time(10, 0))})


def _proximos(elementos, hoy, dias=14, maximo=12):
    limite = hoy + timedelta(days=dias)
    vistos = set()
    resultado = []
    for e in sorted(elementos, key=lambda e: (e["fecha"], e["hora"] or time.min)):
        clave = (e["tipo"], getattr(e["objeto"], "pk", None))
        if hoy <= e["fecha"] <= limite and clave not in vistos:
            vistos.add(clave)
            resultado.append(e)
    return resultado[:maximo]


@login_required
def proyecto_calendario(request, pk):
    proyecto, permisos = _proyecto(request, pk)
    hoy = timezone.localdate()
    primero = calendario.mes_desde_parametro(request.GET.get("mes"), hoy)
    filtro = request.GET.get("ver") if request.GET.get("ver") in FILTROS else "todo"
    desde, hasta = calendario.rango_visible(primero)
    # Para «próximos» se mira hasta 14 días después de hoy aunque el mes mostrado sea otro.
    desde_q, hasta_q = min(desde, hoy), max(hasta, hoy + timedelta(days=14))

    eventos = _eventos_en_rango(proyecto.eventos.all(), desde_q, hasta_q)
    tareas = proyecto.tareas.filter(fecha_vencimiento__range=(desde_q, hasta_q)).select_related("asignado_a")
    if filtro == "mias":
        tareas = tareas.filter(asignado_a=request.user)
    inicio, fin = calendario.limites_datetime(desde_q, hasta_q)
    reuniones = proyecto.reuniones.filter(fecha__gte=inicio, fecha__lt=fin).exclude(estado=Reunion.Estado.CANCELADA)

    elementos = []
    if filtro in ("todo", "eventos"):
        elementos += calendario.elementos_eventos(eventos, desde_q, hasta_q)
        elementos += calendario.elementos_reuniones(reuniones)
    if filtro in ("todo", "tareas", "mias"):
        elementos += calendario.elementos_tareas(tareas, _url_tarea)

    url_base = reverse("proyecto_calendario", args=[pk])
    return render(request, "dashboard/proyectos/calendario.html", {
        "proyecto": proyecto, "permisos": permisos, "form": _form_con_fecha(request),
        "semanas": calendario.construir_mes(primero, [e for e in elementos if desde <= e["fecha"] <= hasta], hoy),
        "proximos": _proximos(elementos, hoy), "filtro": filtro, "filtros": FILTROS,
        "eventos": eventos, "tareas": tareas, "tipos_evento": Evento.Tipo.choices,
        **_navegacion(primero, url_base),
    })


@login_required
@require_POST
def evento_crear(request, pk):
    proyecto, _ = _proyecto(request, pk, "calendario")
    form = EventoForm(request.POST)
    if form.is_valid():
        evento = form.save(commit=False)
        evento.proyecto, evento.creado_por = proyecto, request.user
        if evento.tipo == Evento.Tipo.REUNION and not evento.enlace:
            evento.enlace = nueva_sala(proyecto.nombre)  # cada reunión trae su sala de videollamada
        evento.save()
        ActividadProyecto.registrar(proyecto, request.user, ActividadProyecto.Tipo.EVENTO,
                                    f"{request.user} agendó «{evento.titulo}» para el {timezone.localtime(evento.inicia_en):%d/%m %H:%M}")
        url = f"{reverse('proyecto_calendario', args=[pk])}?mes={timezone.localtime(evento.inicia_en):%Y-%m}"
        Notificacion.avisar(proyecto.personas(), Notificacion.Tipo.EVENTO,
                            f"{request.user} agendó «{evento.titulo}» en {proyecto}", url, excepto=request.user)
        messages.success(request, "Evento agregado al calendario.")
        return redirect(url)
    messages.error(request, "No se pudo crear el evento. Revisa el título y las fechas.")
    return redirect("proyecto_calendario", pk=pk)


def _evento(request, pk, evento_pk):
    proyecto, permisos = _proyecto(request, pk, "calendario")
    return proyecto, get_object_or_404(Evento, pk=evento_pk, proyecto=proyecto)


@login_required
def evento_editar(request, pk, evento_pk):
    proyecto, evento = _evento(request, pk, evento_pk)
    form = EventoForm(request.POST or None, instance=evento)
    if request.method == "POST" and form.is_valid():
        evento = form.save()
        messages.success(request, "Evento actualizado.")
        return redirect(f"{reverse('proyecto_calendario', args=[pk])}?mes={timezone.localtime(evento.inicia_en):%Y-%m}")
    return render(request, "dashboard/proyectos/evento_form.html", {"proyecto": proyecto, "evento": evento, "form": form})


@login_required
@require_POST
def evento_eliminar(request, pk, evento_pk):
    _, evento = _evento(request, pk, evento_pk)
    evento.delete()
    messages.success(request, "Evento eliminado del calendario.")
    return redirect("proyecto_calendario", pk=pk)


def _respuesta_ics(contenido, nombre_archivo):
    respuesta = HttpResponse(contenido, content_type="text/calendar; charset=utf-8")
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre_archivo}"'
    return respuesta


@login_required
def proyecto_calendario_ics(request, pk):
    proyecto, _ = _proyecto(request, pk)
    desde = timezone.now() - timedelta(days=90)  # lo reciente y todo lo futuro
    contenido = calendario.generar_ics(
        f"Xincronix · {proyecto.nombre}",
        eventos=proyecto.eventos.filter(Q(inicia_en__gte=desde) | Q(termina_en__gte=desde)),
        tareas=proyecto.tareas.exclude(fecha_vencimiento__isnull=True).exclude(estado=Tarea.Estado.HECHA),
        reuniones=proyecto.reuniones.filter(fecha__gte=desde).exclude(estado=Reunion.Estado.CANCELADA),
        dominio=request.get_host().split(":")[0] or "xincronix.local",
    )
    return _respuesta_ics(contenido, f"xincronix-proyecto-{proyecto.pk}.ics")


# ---------------------------------------------------------------------------
# Mi calendario: todo lo de mis proyectos en un solo lugar
# ---------------------------------------------------------------------------

def _mis_proyectos(usuario):
    """Proyectos donde la persona participa (no todos los que un admin puede ver)."""
    return Proyecto.objects.filter(Q(creado_por=usuario) | Q(miembros=usuario) | Q(supervisor=usuario)).distinct()


@login_required
def mi_calendario(request):
    hoy = timezone.localdate()
    primero = calendario.mes_desde_parametro(request.GET.get("mes"), hoy)
    desde, hasta = calendario.rango_visible(primero)
    desde_q, hasta_q = min(desde, hoy), max(hasta, hoy + timedelta(days=14))
    proyectos = _mis_proyectos(request.user)
    proyecto_id = request.GET.get("proyecto", "")
    if proyecto_id.isdigit():
        proyectos = proyectos.filter(pk=int(proyecto_id))
    inicio, fin = calendario.limites_datetime(desde_q, hasta_q)

    eventos = _eventos_en_rango(Evento.objects.filter(proyecto__in=proyectos), desde_q, hasta_q).select_related("proyecto")
    tareas = (Tarea.objects.filter(proyecto__in=proyectos, asignado_a=request.user, fecha_vencimiento__range=(desde_q, hasta_q))
              .select_related("proyecto"))
    reuniones = (Reunion.objects.filter(Q(proyecto__in=proyectos), fecha__gte=inicio, fecha__lt=fin)
                 .exclude(estado=Reunion.Estado.CANCELADA).select_related("proyecto"))
    notas = request.user.eventos.filter(fecha_evento__gte=inicio, fecha_evento__lt=fin) if not proyecto_id else EventoCalendario.objects.none()

    elementos = (calendario.elementos_eventos(eventos, desde_q, hasta_q,
                                              url=lambda e: f"{reverse('proyecto_calendario', args=[e.proyecto_id])}?mes={timezone.localtime(e.inicia_en):%Y-%m}")
                 + calendario.elementos_tareas(tareas, _url_tarea)
                 + calendario.elementos_reuniones(reuniones)
                 + calendario.elementos_notas(notas))
    for e in elementos:
        proyecto = getattr(e["objeto"], "proyecto", None)
        e["proyecto"] = proyecto.nombre if proyecto else ""

    url_base = reverse("mi_calendario")
    return render(request, "dashboard/mi_calendario.html", {
        "semanas": calendario.construir_mes(primero, [e for e in elementos if desde <= e["fecha"] <= hasta], hoy),
        "proximos": _proximos(elementos, hoy), "proyectos": _mis_proyectos(request.user).order_by("nombre"),
        "proyecto_id": proyecto_id, "form_nota": NotaCalendarioForm(),
        "notas_proximas": request.user.eventos.filter(fecha_evento__gte=timezone.now()).order_by("fecha_evento")[:6],
        **_navegacion(primero, url_base),
    })


@login_required
@require_POST
def nota_crear(request):
    form = NotaCalendarioForm(request.POST)
    if form.is_valid():
        nota = form.save(commit=False)
        nota.usuario = request.user
        nota.save()
        messages.success(request, "Nota agregada a tu calendario.")
        return redirect(f"{reverse('mi_calendario')}?mes={timezone.localtime(nota.fecha_evento):%Y-%m}")
    messages.error(request, "Revisa la fecha y el texto de la nota.")
    return redirect("mi_calendario")


@login_required
@require_POST
def nota_eliminar(request, nota_pk):
    get_object_or_404(EventoCalendario, pk=nota_pk, usuario=request.user).delete()
    messages.success(request, "Nota eliminada.")
    return redirect("mi_calendario")


@login_required
def mi_calendario_ics(request):
    proyectos = _mis_proyectos(request.user)
    desde = timezone.now() - timedelta(days=90)
    contenido = calendario.generar_ics(
        "Xincronix · Mi calendario",
        eventos=Evento.objects.filter(proyecto__in=proyectos).filter(Q(inicia_en__gte=desde) | Q(termina_en__gte=desde)),
        tareas=Tarea.objects.filter(proyecto__in=proyectos, asignado_a=request.user).exclude(fecha_vencimiento__isnull=True)
        .exclude(estado=Tarea.Estado.HECHA),
        reuniones=Reunion.objects.filter(proyecto__in=proyectos, fecha__gte=desde).exclude(estado=Reunion.Estado.CANCELADA),
        dominio=request.get_host().split(":")[0] or "xincronix.local",
    )
    return _respuesta_ics(contenido, "xincronix-mi-calendario.ics")
