"""Estadísticas de un proyecto, al estilo de los informes de Jira / GitHub Insights.

Todo se calcula con las tareas (fecha de creación y de cierre), sin tablas extra:
* KPIs: avance, puntos, vencidas, bloqueadas, tiempo de ciclo.
* Distribuciones por estado, prioridad, tipo y etiqueta.
* Carga de trabajo por persona.
* Burndown (tareas abiertas por día) con línea ideal hasta la fecha de cierre.
* Throughput (tareas completadas por semana).
* Pronóstico de entrega según la velocidad reciente y un indicador de salud.
"""

import math
from collections import Counter
from datetime import timedelta

from django.utils import timezone

from .models import Tarea

DIAS_BURNDOWN = 30
SEMANAS_THROUGHPUT = 8
DIAS_VELOCIDAD = 14


def _pct(parte, total):
    return round(parte * 100 / total) if total else 0


def _dia(valor):
    return timezone.localtime(valor).date() if valor else None


def _distribucion(conteo, opciones, total):
    return [{"codigo": codigo, "nombre": nombre, "total": conteo.get(codigo, 0), "pct": _pct(conteo.get(codigo, 0), total)}
            for codigo, nombre in opciones]


def burndown(tareas, hoy, fecha_inicio=None, fecha_fin=None, dias=DIAS_BURNDOWN):
    """Tareas abiertas al final de cada día, desde el inicio (o los últimos `dias`) hasta hoy."""
    creadas = [_dia(t.fecha_creacion) for t in tareas if t.fecha_creacion]
    if not creadas:
        return {"etiquetas": [], "reales": [], "ideal": []}
    inicio = max(min(creadas + ([fecha_inicio] if fecha_inicio else [])), hoy - timedelta(days=dias - 1))
    inicio = min(inicio, hoy)
    fin_grafica = max(hoy, fecha_fin) if fecha_fin and fecha_fin >= inicio and (fecha_fin - inicio).days <= 120 else hoy
    etiquetas, reales, dia = [], [], inicio
    while dia <= fin_grafica:
        etiquetas.append(dia.strftime("%d/%m"))
        if dia <= hoy:
            reales.append(sum(1 for t in tareas
                              if _dia(t.fecha_creacion) <= dia and not (t.fecha_completada and _dia(t.fecha_completada) <= dia)))
        dia += timedelta(days=1)
    ideal = []
    if fecha_fin and fecha_fin > inicio and reales:
        # La línea ideal baja desde el alcance total (todas las tareas), no desde las abiertas
        # del primer día: si el equipo creó las tareas después de empezar, arrancaría en 0.
        total_dias = (fecha_fin - inicio).days
        alcance = len(tareas)
        ideal = [round(max(alcance * (1 - i / total_dias), 0), 2) for i in range(len(etiquetas))]
    return {"etiquetas": etiquetas, "reales": reales, "ideal": ideal}


def throughput(tareas, hoy, semanas=SEMANAS_THROUGHPUT):
    """Completadas por semana (lunes a domingo), de la más antigua a la actual."""
    lunes_actual = hoy - timedelta(days=hoy.weekday())
    inicios = [lunes_actual - timedelta(weeks=i) for i in range(semanas - 1, -1, -1)]
    conteo = Counter()
    for t in tareas:
        if t.fecha_completada:
            dia = _dia(t.fecha_completada)
            conteo[dia - timedelta(days=dia.weekday())] += 1
    return {"etiquetas": [f"{lunes:%d/%m}" for lunes in inicios], "valores": [conteo.get(lunes, 0) for lunes in inicios]}


def carga_por_persona(tareas, personas, hoy):
    filas = {p.pk: {"persona": p, "abiertas": 0, "hechas": 0, "puntos_abiertos": 0, "vencidas": 0} for p in personas}
    sin_asignar = {"persona": None, "abiertas": 0, "hechas": 0, "puntos_abiertos": 0, "vencidas": 0}
    for t in tareas:
        fila = filas.get(t.asignado_a_id, sin_asignar) if t.asignado_a_id else sin_asignar
        if t.estado == Tarea.Estado.HECHA:
            fila["hechas"] += 1
        else:
            fila["abiertas"] += 1
            fila["puntos_abiertos"] += t.estimacion or 0
            if t.fecha_vencimiento and t.fecha_vencimiento < hoy:
                fila["vencidas"] += 1
    resultado = sorted(filas.values(), key=lambda f: (-f["abiertas"], -f["hechas"], str(f["persona"])))
    if sin_asignar["abiertas"] or sin_asignar["hechas"]:
        resultado.append(sin_asignar)
    maximo = max([f["abiertas"] + f["hechas"] for f in resultado] + [1])
    for f in resultado:
        f["pct_abiertas"] = _pct(f["abiertas"], maximo)
        f["pct_hechas"] = _pct(f["hechas"], maximo)
    return resultado


def pronostico(abiertas, completadas_recientes, hoy, fecha_fin=None, dias=DIAS_VELOCIDAD):
    """Fecha estimada de terminar todo con la velocidad de los últimos `dias`."""
    velocidad = completadas_recientes / dias
    if not abiertas:
        return {"velocidad": round(velocidad * 7, 1), "fecha": hoy, "dias": 0, "retraso": 0, "texto": "Todas las tareas están terminadas."}
    if velocidad <= 0:
        return {"velocidad": 0, "fecha": None, "dias": None, "retraso": None,
                "texto": "Aún no hay tareas completadas en las últimas dos semanas para estimar una fecha."}
    faltan = math.ceil(abiertas / velocidad)
    fecha = hoy + timedelta(days=faltan)
    retraso = (fecha - fecha_fin).days if fecha_fin else None
    if retraso is None:
        texto = f"Al ritmo actual terminarías alrededor del {fecha:%d/%m/%Y}."
    elif retraso > 0:
        texto = f"Al ritmo actual terminarías el {fecha:%d/%m/%Y}: {retraso} día{'s' if retraso != 1 else ''} después del cierre."
    else:
        texto = f"Al ritmo actual terminarías el {fecha:%d/%m/%Y}, a tiempo para el cierre."
    return {"velocidad": round(velocidad * 7, 1), "fecha": fecha, "dias": faltan, "retraso": retraso, "texto": texto}


def salud(total, abiertas, vencidas, bloqueadas, sin_asignar, es_grupal, retraso):
    """Puntaje de 0 a 100 con los motivos que lo bajan."""
    if not total:
        return {"puntaje": None, "nivel": "sin_datos", "texto": "Sin datos", "motivos": ["Todavía no hay tareas."]}
    puntaje, motivos = 100, []
    if abiertas:
        if vencidas:
            puntaje -= min(45, round(vencidas * 60 / abiertas))
            motivos.append(f"{vencidas} tarea{'s' if vencidas != 1 else ''} vencida{'s' if vencidas != 1 else ''}")
        if bloqueadas:
            puntaje -= min(20, bloqueadas * 7)
            motivos.append(f"{bloqueadas} bloqueada{'s' if bloqueadas != 1 else ''}")
        if es_grupal and sin_asignar:
            puntaje -= min(15, round(sin_asignar * 25 / abiertas))
            motivos.append(f"{sin_asignar} sin responsable")
    if retraso and retraso > 0:
        puntaje -= min(25, 5 + retraso)
        motivos.append(f"pronóstico con {retraso} día{'s' if retraso != 1 else ''} de retraso")
    puntaje = max(puntaje, 0)
    nivel, texto = ("saludable", "Saludable") if puntaje >= 75 else (("atencion", "Requiere atención") if puntaje >= 50 else ("riesgo", "En riesgo"))
    return {"puntaje": puntaje, "nivel": nivel, "texto": texto, "motivos": motivos or ["Todo en orden."]}


def calcular(proyecto, hoy=None):
    hoy = hoy or timezone.localdate()
    tareas = list(proyecto.tareas.select_related("asignado_a").prefetch_related("etiquetas"))
    total = len(tareas)
    hechas = [t for t in tareas if t.estado == Tarea.Estado.HECHA]
    abiertas = [t for t in tareas if t.estado != Tarea.Estado.HECHA]
    vencidas = sum(1 for t in abiertas if t.fecha_vencimiento and t.fecha_vencimiento < hoy)
    bloqueadas = sum(1 for t in abiertas if t.bloqueada)
    sin_asignar = sum(1 for t in abiertas if not t.asignado_a_id)
    hace_7, hace_velocidad = hoy - timedelta(days=6), hoy - timedelta(days=DIAS_VELOCIDAD - 1)
    completadas_7 = sum(1 for t in hechas if t.fecha_completada and _dia(t.fecha_completada) >= hace_7)
    completadas_vel = sum(1 for t in hechas if t.fecha_completada and _dia(t.fecha_completada) >= hace_velocidad)
    creadas_7 = sum(1 for t in tareas if _dia(t.fecha_creacion) >= hace_7)

    ciclos = [(t.fecha_completada - t.fecha_creacion).total_seconds() / 86400 for t in hechas if t.fecha_completada]
    ciclo = round(sum(ciclos) / len(ciclos), 1) if ciclos else None

    conteo_etiquetas = Counter()
    nombres_etiquetas = {}
    for t in tareas:
        for e in t.etiquetas.all():
            conteo_etiquetas[e.pk] += 1
            nombres_etiquetas[e.pk] = e
    por_etiqueta = [{"etiqueta": nombres_etiquetas[pk], "total": n, "pct": _pct(n, total)} for pk, n in conteo_etiquetas.most_common(10)]

    puntos_total = sum(t.estimacion or 0 for t in tareas)
    puntos_hechos = sum(t.estimacion or 0 for t in hechas)
    prono = pronostico(len(abiertas), completadas_vel, hoy, proyecto.fecha_fin)
    return {
        "total": total, "hechas": len(hechas), "abiertas": len(abiertas), "avance": _pct(len(hechas), total),
        "vencidas": vencidas, "bloqueadas": bloqueadas, "sin_asignar": sin_asignar,
        "en_progreso": sum(1 for t in tareas if t.estado == Tarea.Estado.EN_PROGRESO),
        "puntos_total": puntos_total, "puntos_hechos": puntos_hechos, "avance_puntos": _pct(puntos_hechos, puntos_total),
        "completadas_7": completadas_7, "creadas_7": creadas_7, "ciclo_promedio": ciclo,
        "por_estado": _distribucion(Counter(t.estado for t in tareas), Tarea.Estado.choices, total),
        "por_prioridad": _distribucion(Counter(t.prioridad for t in tareas), Tarea.Prioridad.choices, total),
        "por_tipo": _distribucion(Counter(t.tipo for t in tareas), Tarea.Tipo.choices, total),
        "por_etiqueta": por_etiqueta,
        "carga": carga_por_persona(tareas, proyecto.personas(), hoy),
        "burndown": burndown(tareas, hoy, proyecto.fecha_inicio, proyecto.fecha_fin),
        "throughput": throughput(tareas, hoy),
        "pronostico": prono,
        "salud": salud(total, len(abiertas), vencidas, bloqueadas, sin_asignar, proyecto.es_grupal, prono["retraso"]),
    }


def filas_csv(proyecto):
    """Tareas para exportar (una fila por tarea)."""
    yield ["Clave", "Título", "Tipo", "Estado", "Prioridad", "Puntos", "Responsable", "Etiquetas",
           "Fecha límite", "Creada", "Completada", "Bloqueada"]
    tareas = proyecto.tareas.select_related("asignado_a").prefetch_related("etiquetas").order_by("pk")
    for t in tareas:
        yield [t.clave, t.titulo, t.get_tipo_display(), t.get_estado_display(), t.get_prioridad_display(),
               t.estimacion if t.estimacion is not None else "", str(t.asignado_a or ""),
               ", ".join(e.nombre for e in t.etiquetas.all()),
               t.fecha_vencimiento.isoformat() if t.fecha_vencimiento else "",
               timezone.localtime(t.fecha_creacion).strftime("%Y-%m-%d %H:%M"),
               timezone.localtime(t.fecha_completada).strftime("%Y-%m-%d %H:%M") if t.fecha_completada else "",
               "Sí" if t.bloqueada else "No"]


def escapar_celda(valor):
    """Evita inyección de fórmulas al abrir el CSV en Excel (=, +, -, @)."""
    texto = str(valor)
    return "'" + texto if texto[:1] in ("=", "+", "-", "@", "\t", "\r") else texto

