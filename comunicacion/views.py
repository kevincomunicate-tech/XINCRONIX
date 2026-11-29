"""Comunicación del equipo: chat del proyecto, mensajes directos, videollamadas y notificaciones.

Reglas de privacidad:
* El chat de un proyecto lo leen quienes pueden ver el proyecto; escriben solo
  sus participantes (líder, integrantes y supervisor), y solo si es grupal.
* Un mensaje directo solo se puede enviar a alguien con quien se comparte al
  menos un proyecto. Las conversaciones ya existentes se pueden seguir leyendo.
* Las actualizaciones en vivo son por consulta periódica (JSON): no requieren
  servidores extra ni websockets.
"""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from cuentas.models import Usuario
from dashboard.forms import InvitacionForm
from dashboard.models import ActividadProyecto, Evento, InvitacionProyecto, Proyecto
from dashboard.views import _proyecto

from .models import Mensaje, MensajeProyecto, Notificacion, Reunion
from .videollamadas import nueva_sala

MAX_MENSAJE = 2000
MENSAJES_EN_PANTALLA = 80
DURACION_LLAMADA = timedelta(hours=3)  # una llamada «en curso» más vieja se considera terminada
RELACIONES_PARTICIPANTE = {"lider", "supervisor", "editor", "lector"}


def _contenido(request):
    contenido = (request.POST.get("contenido") or "").strip()
    if not contenido:
        return None
    return contenido[:MAX_MENSAJE]


def _quiere_json(request):
    return "application/json" in request.headers.get("Accept", "")


def _despues(request):
    valor = request.GET.get("despues", "0")
    if not valor.isascii() or not valor.isdigit() or len(valor) > 18:
        raise Http404
    return int(valor)


def _hora(valor):
    return timezone.localtime(valor).strftime("%d/%m %H:%M")


# ---------------------------------------------------------------------------
# Equipo del proyecto
# ---------------------------------------------------------------------------

def _es_participante(proyecto, usuario):
    return proyecto.relacion_con(usuario) in RELACIONES_PARTICIPANTE


def _llamada_activa(proyecto):
    return (proyecto.reuniones.filter(estado=Reunion.Estado.EN_CURSO, fecha__gte=timezone.now() - DURACION_LLAMADA)
            .select_related("organizador").order_by("-fecha").first())


def _json_mensaje_equipo(mensaje, usuario):
    autor = mensaje.autor
    return {
        "id": mensaje.pk, "autor": str(autor) if autor else "Xincronix", "iniciales": autor.iniciales if autor else "XN",
        "propio": bool(autor and autor.pk == usuario.pk), "contenido": mensaje.contenido, "tipo": mensaje.tipo,
        "enlace": mensaje.enlace, "hora": _hora(mensaje.fecha),
    }


@login_required
def proyecto_equipo(request, pk):
    proyecto, permisos = _proyecto(request, pk)
    recientes = list(proyecto.mensajes_equipo.select_related("autor").order_by("-pk")[:MENSAJES_EN_PANTALLA])[::-1]
    for mensaje in recientes:
        mensaje.propio = mensaje.autor_id == request.user.pk
    ahora = timezone.now()
    return render(request, "comunicacion/equipo.html", {
        "proyecto": proyecto, "permisos": permisos, "mensajes_chat": recientes,
        "ultimo_id": recientes[-1].pk if recientes else 0,
        "puede_escribir": proyecto.es_grupal and _es_participante(proyecto, request.user),
        "llamada": _llamada_activa(proyecto),
        "miembros": proyecto.proyectomiembro_set.select_related("usuario").filter(usuario__is_active=True),
        "reuniones_proximas": proyecto.eventos.filter(tipo=Evento.Tipo.REUNION, inicia_en__gte=ahora - timedelta(hours=1)).order_by("inicia_en")[:5],
        "invitaciones": proyecto.invitaciones.filter(estado=InvitacionProyecto.Estado.PENDIENTE, vence_en__gt=ahora),
        "form_invitacion": InvitacionForm() if "invitaciones" in permisos else None,
        "max_mensaje": MAX_MENSAJE,
    })


@login_required
@require_GET
def equipo_mensajes(request, pk):
    proyecto, _ = _proyecto(request, pk)
    nuevos = proyecto.mensajes_equipo.filter(pk__gt=_despues(request)).select_related("autor").order_by("pk")[:100]
    llamada = _llamada_activa(proyecto)
    return JsonResponse({
        "mensajes": [_json_mensaje_equipo(m, request.user) for m in nuevos],
        "llamada": {"id": llamada.pk, "enlace": llamada.enlace, "organizador": str(llamada.organizador or "")} if llamada else None,
    })


@login_required
@require_POST
def equipo_enviar(request, pk):
    proyecto, _ = _proyecto(request, pk)
    if not proyecto.es_grupal or not _es_participante(proyecto, request.user):
        raise PermissionDenied("Solo los participantes de un proyecto grupal pueden escribir en el chat.")
    contenido = _contenido(request)
    if not contenido:
        if _quiere_json(request):
            return JsonResponse({"error": "Escribe un mensaje."}, status=400)
        messages.error(request, "Escribe un mensaje.")
        return redirect("proyecto_equipo", pk=pk)
    mensaje = MensajeProyecto.objects.create(proyecto=proyecto, autor=request.user, contenido=contenido)
    if _quiere_json(request):
        return JsonResponse({"mensaje": _json_mensaje_equipo(mensaje, request.user)}, status=201)
    return redirect(f"{reverse('proyecto_equipo', args=[pk])}#chat")


@login_required
@require_POST
def equipo_llamada(request, pk):
    """Inicia (o retoma) la videollamada del equipo y abre la sala."""
    proyecto, _ = _proyecto(request, pk)
    if not proyecto.es_grupal or not _es_participante(proyecto, request.user):
        raise PermissionDenied("Solo los participantes de un proyecto grupal pueden iniciar llamadas.")
    llamada = _llamada_activa(proyecto)
    if llamada is None:
        llamada = Reunion.objects.create(nombre=f"Llamada de {proyecto.nombre}"[:150], enlace=nueva_sala(proyecto.nombre),
                                         fecha=timezone.now(), estado=Reunion.Estado.EN_CURSO, proyecto=proyecto,
                                         organizador=request.user)
        MensajeProyecto.objects.create(proyecto=proyecto, autor=request.user, tipo=MensajeProyecto.Tipo.LLAMADA,
                                       contenido=f"{request.user} inició una videollamada.", enlace=llamada.enlace)
        ActividadProyecto.registrar(proyecto, request.user, ActividadProyecto.Tipo.LLAMADA, f"{request.user} inició una videollamada del equipo")
        Notificacion.avisar(proyecto.personas(), Notificacion.Tipo.LLAMADA,
                            f"{request.user} inició una videollamada en {proyecto}", reverse("proyecto_equipo", args=[pk]),
                            excepto=request.user)
    return redirect(llamada.enlace)


@login_required
@require_POST
def equipo_llamada_finalizar(request, pk, reunion_pk):
    proyecto, permisos = _proyecto(request, pk)
    llamada = get_object_or_404(Reunion, pk=reunion_pk, proyecto=proyecto, estado=Reunion.Estado.EN_CURSO)
    if llamada.organizador_id != request.user.pk and "miembros" not in permisos:
        raise PermissionDenied("Solo quien inició la llamada o el líder pueden terminarla.")
    llamada.estado = Reunion.Estado.FINALIZADA
    llamada.save(update_fields=["estado"])
    MensajeProyecto.objects.create(proyecto=proyecto, autor=request.user, tipo=MensajeProyecto.Tipo.SISTEMA,
                                   contenido=f"{request.user} terminó la videollamada.")
    messages.info(request, "La videollamada terminó.")
    return redirect("proyecto_equipo", pk=pk)


# ---------------------------------------------------------------------------
# Mensajes directos
# ---------------------------------------------------------------------------

def proyectos_de(usuario):
    return Proyecto.objects.filter(Q(creado_por=usuario) | Q(miembros=usuario) | Q(supervisor=usuario))


def contactos_de(usuario):
    """Personas activas con las que se comparte al menos un proyecto."""
    proyectos = proyectos_de(usuario).values("pk")
    return (Usuario.objects.filter(is_active=True)
            .filter(Q(proyectos_creados__in=proyectos) | Q(proyectos__in=proyectos) | Q(proyectos_supervisados__in=proyectos))
            .exclude(pk=usuario.pk).distinct().order_by("first_name", "last_name"))


def _entre(a, b):
    return Mensaje.objects.filter(Q(remitente=a, destinatario=b) | Q(remitente=b, destinatario=a))


def _otra_persona(request, usuario_pk, para_escribir=False):
    if usuario_pk == request.user.pk:
        raise Http404
    otra = get_object_or_404(Usuario, pk=usuario_pk)
    es_contacto = contactos_de(request.user).filter(pk=otra.pk).exists()
    if para_escribir and (not es_contacto or not otra.is_active):
        raise PermissionDenied("Solo puedes escribir a personas con las que compartes un proyecto.")
    if not es_contacto and not _entre(request.user, otra).exists():
        raise Http404
    return otra, es_contacto


def _json_mensaje_directo(mensaje, usuario):
    return {"id": mensaje.pk, "propio": mensaje.remitente_id == usuario.pk, "contenido": mensaje.contenido,
            "hora": _hora(mensaje.fecha_envio), "autor": str(mensaje.remitente)}


@login_required
def bandeja(request):
    conversaciones = {}
    recientes = (Mensaje.objects.filter(Q(remitente=request.user) | Q(destinatario=request.user))
                 .select_related("remitente", "destinatario").order_by("-fecha_envio")[:500])
    for m in recientes:
        otra = m.destinatario if m.remitente_id == request.user.pk else m.remitente
        fila = conversaciones.setdefault(otra.pk, {"persona": otra, "ultimo": m, "sin_leer": 0})
        if m.destinatario_id == request.user.pk and not m.leido:
            fila["sin_leer"] += 1
    contactos = list(contactos_de(request.user))
    return render(request, "comunicacion/bandeja.html", {
        "conversaciones": list(conversaciones.values()),
        "sin_conversacion": [c for c in contactos if c.pk not in conversaciones],
    })


@login_required
@require_http_methods(["GET", "POST"])
def conversacion(request, usuario_pk):
    if request.method == "POST":
        otra, es_contacto = _otra_persona(request, usuario_pk, para_escribir=True)
        contenido = _contenido(request)
        if not contenido:
            if _quiere_json(request):
                return JsonResponse({"error": "Escribe un mensaje."}, status=400)
            messages.error(request, "Escribe un mensaje.")
            return redirect("conversacion", usuario_pk=usuario_pk)
        mensaje = Mensaje.objects.create(remitente=request.user, destinatario=otra, contenido=contenido)
        _avisar_mensaje(request.user, otra)
        if _quiere_json(request):
            return JsonResponse({"mensaje": _json_mensaje_directo(mensaje, request.user)}, status=201)
        return redirect(f"{reverse('conversacion', args=[usuario_pk])}#ultimo")
    otra, es_contacto = _otra_persona(request, usuario_pk)
    _entre(request.user, otra).filter(destinatario=request.user, leido=False).update(leido=True)
    mensajes_lista = list(_entre(request.user, otra).select_related("remitente").order_by("-pk")[:MENSAJES_EN_PANTALLA])[::-1]
    for mensaje in mensajes_lista:
        mensaje.propio = mensaje.remitente_id == request.user.pk
    compartidos = proyectos_de(request.user).filter(Q(creado_por=otra) | Q(miembros=otra) | Q(supervisor=otra)).distinct()
    return render(request, "comunicacion/conversacion.html", {
        "otra": otra, "mensajes_chat": mensajes_lista, "puede_escribir": es_contacto and otra.is_active,
        "ultimo_id": mensajes_lista[-1].pk if mensajes_lista else 0, "proyectos_compartidos": compartidos[:5],
        "max_mensaje": MAX_MENSAJE,
    })


def _avisar_mensaje(remitente, destinatario):
    """Una sola notificación sin leer por conversación (no una por mensaje)."""
    url = reverse("conversacion", args=[remitente.pk])
    if not Notificacion.objects.filter(usuario=destinatario, tipo=Notificacion.Tipo.MENSAJE, url=url, leida=False).exists():
        Notificacion.avisar([destinatario], Notificacion.Tipo.MENSAJE, f"{remitente} te envió un mensaje", url)


@login_required
@require_GET
def conversacion_nuevos(request, usuario_pk):
    otra, _ = _otra_persona(request, usuario_pk)
    nuevos = list(_entre(request.user, otra).filter(pk__gt=_despues(request)).select_related("remitente").order_by("pk")[:100])
    Mensaje.objects.filter(pk__in=[m.pk for m in nuevos if m.destinatario_id == request.user.pk and not m.leido]).update(leido=True)
    return JsonResponse({"mensajes": [_json_mensaje_directo(m, request.user) for m in nuevos]})


@login_required
@require_POST
def llamada_directa(request, usuario_pk):
    """Videollamada uno a uno: deja el enlace en la conversación y abre la sala."""
    otra, _ = _otra_persona(request, usuario_pk, para_escribir=True)
    sala = nueva_sala(f"{request.user.first_name}-{otra.first_name}")
    Reunion.objects.create(nombre=f"Llamada: {request.user} y {otra}"[:150], enlace=sala, fecha=timezone.now(),
                           estado=Reunion.Estado.EN_CURSO, organizador=request.user)
    Mensaje.objects.create(remitente=request.user, destinatario=otra, contenido=f"📞 Te invito a una videollamada: {sala}")
    Notificacion.avisar([otra], Notificacion.Tipo.LLAMADA, f"{request.user} te está llamando",
                        reverse("conversacion", args=[request.user.pk]))
    return redirect(sala)


# ---------------------------------------------------------------------------
# Notificaciones
# ---------------------------------------------------------------------------

@login_required
def notificaciones(request):
    return render(request, "comunicacion/notificaciones.html", {
        "notificaciones": request.user.notificaciones.all()[:60],
    })


@login_required
@require_POST
def notificaciones_leer_todas(request):
    request.user.notificaciones.filter(leida=False).update(leida=True)
    messages.success(request, "Todas las notificaciones quedaron como leídas.")
    return redirect("notificaciones")


@login_required
def notificacion_abrir(request, pk):
    notificacion = get_object_or_404(Notificacion, pk=pk, usuario=request.user)
    if not notificacion.leida:
        notificacion.leida = True
        notificacion.save(update_fields=["leida"])
    url = notificacion.url
    # Solo rutas internas: nunca redirige a otro sitio aunque la URL guardada se altere.
    if url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return redirect(url)
    return redirect("notificaciones")
