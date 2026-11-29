"""Calendario: cuadrícula mensual, elementos por día y exportación iCalendar (.ics).

Funciones sin vistas para poder probarlas solas. Un «elemento» del calendario es
un diccionario con: tipo (evento, tarea, reunion o nota), titulo, fecha, hora,
clase (para el color), url y objeto.
"""

import calendar as cal
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone

from django.utils import timezone

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]
DIAS_SEMANA = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
MAX_DIAS_EVENTO = 62  # un evento largo se pinta como mucho en estos días (evita bucles enormes)


def mes_desde_parametro(valor, hoy=None):
    """'2026-11' -> date(2026, 11, 1). Si no es válido, el mes actual."""
    hoy = hoy or timezone.localdate()
    try:
        anio, mes = (int(parte) for parte in str(valor).split("-"))
        if 1900 <= anio <= 2999 and 1 <= mes <= 12:
            return date(anio, mes, 1)
    except (TypeError, ValueError):
        pass
    return hoy.replace(day=1)


def mes_vecino(primero, pasos):
    indice = primero.year * 12 + primero.month - 1 + pasos
    return date(indice // 12, indice % 12 + 1, 1)


def rango_visible(primero):
    """Primer lunes y último domingo que se ven en la cuadrícula del mes."""
    inicio = primero - timedelta(days=primero.weekday())
    ultimo = primero.replace(day=cal.monthrange(primero.year, primero.month)[1])
    fin = ultimo + timedelta(days=6 - ultimo.weekday())
    return inicio, fin


def nombre_mes(primero):
    return f"{MESES[primero.month - 1].capitalize()} {primero.year}"


def construir_mes(primero, elementos, hoy=None):
    """Semanas (listas de 7 días) con los elementos de cada día ya ordenados."""
    hoy = hoy or timezone.localdate()
    por_dia = defaultdict(list)
    for elemento in elementos:
        por_dia[elemento["fecha"]].append(elemento)
    inicio, fin = rango_visible(primero)
    semanas, semana, dia = [], [], inicio
    while dia <= fin:
        items = sorted(por_dia.get(dia, []), key=lambda e: (e["hora"] is not None, e["hora"] or time.min, e["titulo"]))
        semana.append({"fecha": dia, "en_mes": dia.month == primero.month, "es_hoy": dia == hoy,
                       "fin_de_semana": dia.weekday() >= 5, "items": items})
        if len(semana) == 7:
            semanas.append(semana)
            semana = []
        dia += timedelta(days=1)
    return semanas


def _local(valor):
    return timezone.localtime(valor) if timezone.is_aware(valor) else valor


def elementos_eventos(eventos, desde, hasta, url=None):
    """Un evento de varios días aparece en cada día que abarca (dentro del rango)."""
    resultado = []
    for evento in eventos:
        inicio = _local(evento.inicia_en)
        fin = _local(evento.termina_en) if evento.termina_en else inicio
        dia = max(inicio.date(), desde)
        ultimo = min(fin.date(), hasta, inicio.date() + timedelta(days=MAX_DIAS_EVENTO))
        while dia <= ultimo:
            resultado.append({
                "tipo": "evento", "titulo": evento.titulo, "fecha": dia,
                "hora": None if evento.todo_el_dia or dia != inicio.date() else inicio.time(),
                "clase": f"cal-evento-{evento.tipo}", "url": url(evento) if url else "", "objeto": evento,
            })
            dia += timedelta(days=1)
    return resultado


def elementos_tareas(tareas, url=None):
    return [{
        "tipo": "tarea", "titulo": tarea.titulo, "fecha": tarea.fecha_vencimiento, "hora": None,
        "clase": "cal-tarea-hecha" if tarea.estado == "hecha" else ("cal-tarea-vencida" if tarea.vencida else "cal-tarea"),
        "url": url(tarea) if url else "", "objeto": tarea,
    } for tarea in tareas if tarea.fecha_vencimiento]


def elementos_reuniones(reuniones, url=None):
    return [{
        "tipo": "reunion", "titulo": reunion.nombre, "fecha": _local(reunion.fecha).date(), "hora": _local(reunion.fecha).time(),
        "clase": "cal-reunion", "url": url(reunion) if url else reunion.enlace, "objeto": reunion,
    } for reunion in reuniones]


def elementos_notas(notas):
    return [{
        "tipo": "nota", "titulo": nota.nota or "Nota personal", "fecha": _local(nota.fecha_evento).date(),
        "hora": _local(nota.fecha_evento).time(), "clase": "cal-nota", "url": "", "objeto": nota,
    } for nota in notas]


def limites_datetime(desde, hasta):
    """Rango [desde 00:00, hasta+1 00:00) en la zona horaria activa, para filtrar DateTimeField."""
    zona = timezone.get_current_timezone()
    return (timezone.make_aware(datetime.combine(desde, time.min), zona),
            timezone.make_aware(datetime.combine(hasta + timedelta(days=1), time.min), zona))


# ---------------------------------------------------------------------------
# iCalendar (RFC 5545): para importar en Google Calendar, Outlook o Apple Calendar
# ---------------------------------------------------------------------------

def _escapar(texto):
    texto = (texto or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return texto.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")


def _plegar(linea):
    """Las líneas largas se parten cada 75 octetos (sin cortar caracteres UTF-8)."""
    partes, actual = [], ""
    for caracter in linea:
        if len((actual + caracter).encode("utf-8")) > 75:
            partes.append(actual)
            actual = " " + caracter
        else:
            actual += caracter
    partes.append(actual)
    return "\r\n".join(partes)


def _formato_utc(valor):
    return valor.astimezone(dt_timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def generar_ics(nombre, eventos=(), tareas=(), reuniones=(), dominio="xincronix.local"):
    sello = _formato_utc(timezone.now())
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Xincronix//Calendario de proyectos//ES",
              "CALSCALE:GREGORIAN", "METHOD:PUBLISH", f"X-WR-CALNAME:{_escapar(nombre)}"]
    for evento in eventos:
        lineas += ["BEGIN:VEVENT", f"UID:evento-{evento.pk}@{dominio}", f"DTSTAMP:{sello}"]
        if evento.todo_el_dia:
            inicio = _local(evento.inicia_en).date()
            fin = (_local(evento.termina_en).date() if evento.termina_en else inicio) + timedelta(days=1)
            lineas += [f"DTSTART;VALUE=DATE:{inicio:%Y%m%d}", f"DTEND;VALUE=DATE:{fin:%Y%m%d}"]
        else:
            lineas.append(f"DTSTART:{_formato_utc(evento.inicia_en)}")
            fin = evento.termina_en or evento.inicia_en + timedelta(hours=1)
            lineas.append(f"DTEND:{_formato_utc(fin)}")
        lineas.append(f"SUMMARY:{_escapar(evento.titulo)}")
        descripcion = evento.descripcion or ""
        if evento.enlace:
            descripcion = f"{descripcion}\n{evento.enlace}".strip()
            lineas.append(f"URL:{evento.enlace}")
        if descripcion:
            lineas.append(f"DESCRIPTION:{_escapar(descripcion)}")
        lineas += [f"CATEGORIES:{_escapar(evento.get_tipo_display())}", "END:VEVENT"]
    for tarea in tareas:
        if not tarea.fecha_vencimiento:
            continue
        lineas += ["BEGIN:VEVENT", f"UID:tarea-{tarea.pk}@{dominio}", f"DTSTAMP:{sello}",
                   f"DTSTART;VALUE=DATE:{tarea.fecha_vencimiento:%Y%m%d}",
                   f"DTEND;VALUE=DATE:{tarea.fecha_vencimiento + timedelta(days=1):%Y%m%d}",
                   f"SUMMARY:{_escapar('Vence: ' + tarea.titulo)}",
                   f"DESCRIPTION:{_escapar(f'Tarea {tarea.clave} · {tarea.get_estado_display()} · prioridad {tarea.get_prioridad_display().lower()}')}",
                   "CATEGORIES:Tarea", "END:VEVENT"]
    for reunion in reuniones:
        lineas += ["BEGIN:VEVENT", f"UID:reunion-{reunion.pk}@{dominio}", f"DTSTAMP:{sello}",
                   f"DTSTART:{_formato_utc(reunion.fecha)}", f"DTEND:{_formato_utc(reunion.fecha + timedelta(hours=1))}",
                   f"SUMMARY:{_escapar(reunion.nombre)}"]
        if reunion.enlace:
            lineas += [f"URL:{reunion.enlace}", f"DESCRIPTION:{_escapar('Videollamada: ' + reunion.enlace)}"]
        lineas += ["CATEGORIES:Reunión", "END:VEVENT"]
    lineas.append("END:VCALENDAR")
    return "\r\n".join(_plegar(linea) for linea in lineas) + "\r\n"
