"""«Lo que le falta a tu proyecto»: recomendaciones a partir de la encuesta inicial.

La encuesta de orientación guarda en el proyecto la finalidad, la metodología, la
modalidad y el contexto educativo. Con eso y con el estado real (tareas, equipo,
fechas, calendario) se arma una lista priorizada de lo que conviene hacer.

Son reglas deterministas: funcionan sin clave de Gemini y son fáciles de probar.
El asistente IA recibe esta misma lista para proponer un plan detallado.
"""

from dataclasses import dataclass, field

from django.urls import reverse
from django.utils import timezone

from .models import Evento, Proyecto, Tarea

PALABRAS_DESPLIEGUE = ("deploy", "despliegue", "desplegar", "ci/cd", "pipeline", "servidor", "hosting", "producción", "docker")
PESO = {"alta": 0, "media": 1, "baja": 2}


@dataclass
class Sugerencia:
    clave: str
    nivel: str  # alta, media o baja
    titulo: str
    detalle: str
    icono: str = "bi-lightbulb"
    url: str = ""
    accion: str = ""
    extra: dict = field(default_factory=dict)


def sugerencias_para(proyecto, hoy=None):
    """Lista ordenada por importancia (alta primero)."""
    hoy = hoy or timezone.localdate()
    tareas = list(proyecto.tareas.only("titulo", "estado", "estimacion", "asignado_a_id", "fecha_vencimiento", "tipo"))
    abiertas = [t for t in tareas if t.estado != Tarea.Estado.HECHA]
    url_tablero = reverse("proyecto_tablero", args=[proyecto.pk])
    url_editar = reverse("proyecto_editar", args=[proyecto.pk])
    url_calendario = reverse("proyecto_calendario", args=[proyecto.pk])
    url_detalle = reverse("proyecto_detalle", args=[proyecto.pk])
    resultado = []

    def agregar(*args, **kwargs):
        resultado.append(Sugerencia(*args, **kwargs))

    # --- Base: sin tareas no hay plan -----------------------------------------------------
    if not tareas:
        agregar("sin_tareas", "alta", "Crea las primeras tareas",
                "El tablero está vacío. Divide el proyecto en entregables pequeños o pide al asistente IA una propuesta inicial.",
                "bi-list-check", url_tablero, "Abrir tablero")

    if len((proyecto.descripcion or "").strip()) < 60:
        agregar("descripcion_corta", "baja", "Amplía la descripción",
                "Una descripción con objetivo, usuarios y alcance ayuda al equipo y le da mejor contexto a la IA.",
                "bi-card-text", url_editar, "Editar proyecto")

    # --- Equipo (modalidad de la encuesta) -------------------------------------------------
    personas = proyecto.personas().count()
    if proyecto.es_grupal and personas <= 1:
        agregar("invitar_equipo", "alta", "Invita a tu equipo",
                "Elegiste trabajar en grupo, pero todavía estás solo. Invita a tus compañeros para repartir tareas, chatear y hacer llamadas.",
                "bi-people", url_detalle + "#equipo", "Invitar")
    if proyecto.es_grupal and personas > 1:
        sin_responsable = sum(1 for t in abiertas if not t.asignado_a_id)
        if sin_responsable:
            agregar("sin_responsable", "media", f"Asigna responsable a {sin_responsable} tarea{'s' if sin_responsable != 1 else ''}",
                    "En un equipo, cada tarea abierta debería tener una persona a cargo.", "bi-person-check", url_tablero, "Asignar")

    # --- Fechas ----------------------------------------------------------------------------
    if not proyecto.fecha_fin:
        agregar("sin_fecha_fin", "media", "Define la fecha de cierre",
                "Con una fecha de cierre se calcula el burndown, el pronóstico de entrega y la salud del proyecto.",
                "bi-flag", url_editar, "Agregar fecha")
    elif proyecto.fecha_fin < hoy and proyecto.estado not in (Proyecto.Estado.COMPLETADO, Proyecto.Estado.CANCELADO):
        agregar("fecha_fin_pasada", "alta", "La fecha de cierre ya pasó",
                "Actualiza la fecha de cierre o marca el proyecto como completado.", "bi-calendar-x", url_editar, "Revisar")
    vencidas = sum(1 for t in abiertas if t.fecha_vencimiento and t.fecha_vencimiento < hoy)
    if vencidas:
        agregar("vencidas", "alta", f"Reprograma {vencidas} tarea{'s' if vencidas != 1 else ''} vencida{'s' if vencidas != 1 else ''}",
                "Hay tareas abiertas con la fecha límite vencida. Ajusta fechas o prioridades.", "bi-alarm", url_tablero, "Ver tablero")

    # --- Finalidad -------------------------------------------------------------------------
    if proyecto.finalidad == Proyecto.Finalidad.EDUCATIVO:
        if not proyecto.supervisor_id:
            agregar("sin_supervisor", "media", "Vincula a tu profesor",
                    "Es un proyecto educativo sin supervisor: el profesor puede seguir el avance y dejar correcciones.",
                    "bi-mortarboard", url_editar, "Elegir supervisor")
        if not proyecto.contexto_educativo:
            agregar("sin_contexto", "baja", "Indica el curso o reto",
                    "Registrar el curso o la institución ayuda a ubicar el proyecto y sus entregas.", "bi-bookmark")
        if not proyecto.eventos.filter(tipo=Evento.Tipo.ENTREGA).exists():
            agregar("sin_entregas", "media", "Agenda las entregas del curso",
                    "Agrega al calendario las fechas de entrega para verlas junto a las tareas.", "bi-calendar-check",
                    url_calendario, "Abrir calendario")
    if proyecto.finalidad in (Proyecto.Finalidad.COMERCIAL, Proyecto.Finalidad.DESPLIEGUE, Proyecto.Finalidad.PERSONAL) \
            and not proyecto.repositorio_url:
        agregar("sin_repositorio", "media", "Enlaza el repositorio",
                "Conecta el repositorio de GitHub para ver commits, issues y pull requests desde el proyecto.",
                "bi-github", url_editar, "Agregar repositorio")
    if proyecto.finalidad == Proyecto.Finalidad.DESPLIEGUE and tareas:
        textos = " ".join(t.titulo.lower() for t in tareas)
        if not any(palabra in textos for palabra in PALABRAS_DESPLIEGUE):
            agregar("sin_despliegue", "media", "Planea el despliegue",
                    "El objetivo es llegar a producción, pero no hay tareas de despliegue: CI/CD, servidor, variables de entorno, respaldos y monitoreo.",
                    "bi-cloud-upload", url_tablero, "Agregar tareas")
    if proyecto.finalidad == Proyecto.Finalidad.COMERCIAL and tareas and not any(t.tipo == Tarea.Tipo.HISTORIA for t in tareas):
        agregar("sin_historias", "baja", "Escribe historias de usuario",
                "Para un producto comercial, las historias de usuario mantienen el foco en lo que necesita el cliente.",
                "bi-person-hearts", url_tablero, "Crear historia")
    if not proyecto.tecnologia:
        agregar("sin_tecnologia", "baja", "Define el stack tecnológico",
                "Indica lenguajes, frameworks y base de datos para que el equipo y la IA sepan con qué se construye.",
                "bi-cpu", url_editar, "Editar proyecto")

    # --- Metodología -----------------------------------------------------------------------
    if proyecto.metodologia == Proyecto.Metodologia.SCRUM:
        if abiertas and sum(1 for t in abiertas if t.estimacion is None) > len(abiertas) / 2:
            agregar("sin_estimacion", "media", "Estima las tareas en puntos",
                    "En Scrum, estimar permite medir la velocidad del equipo y planear sprints realistas.",
                    "bi-123", url_tablero, "Estimar")
        if not proyecto.eventos.filter(tipo=Evento.Tipo.REUNION).exists():
            agregar("sin_ceremonias", "media", "Programa las ceremonias de Scrum",
                    "Agenda la planeación del sprint, la daily y la retrospectiva en el calendario.", "bi-people-fill",
                    url_calendario, "Programar")
    elif proyecto.metodologia == Proyecto.Metodologia.KANBAN and not proyecto.limites_wip and len(tareas) >= 3:
        agregar("sin_wip", "baja", "Define límites de trabajo en curso (WIP)",
                "Limitar cuántas tareas hay «En progreso» evita cuellos de botella. Se configura desde el tablero.",
                "bi-speedometer2", url_tablero, "Configurar")
    elif proyecto.metodologia == Proyecto.Metodologia.POMODORO and abiertas:
        agregar("pomodoro", "baja", "Divide las tareas en bloques de 25 minutos",
                "Usa la lista de verificación de cada tarea para partirla en pasos que quepan en un pomodoro.",
                "bi-stopwatch", url_tablero, "Ver tareas")
    elif proyecto.metodologia == Proyecto.Metodologia.GAES and proyecto.es_grupal and personas <= 2:
        agregar("gaes_roles", "baja", "Reparte los roles del GAES",
                "Un GAES funciona mejor con roles definidos: líder, desarrollo, documentación y pruebas.", "bi-diagram-3")

    resultado.sort(key=lambda s: PESO[s.nivel])
    return resultado


def pregunta_para_ia(proyecto, sugerencias):
    """Texto listo para el asistente: pide un plan concreto a partir del diagnóstico."""
    if not sugerencias:
        return f"Revisa el proyecto «{proyecto.nombre}» y propón los próximos pasos más importantes."
    puntos = "\n".join(f"- {s.titulo}: {s.detalle}" for s in sugerencias[:8])
    return (f"Según la encuesta inicial y el estado del proyecto, a «{proyecto.nombre}» le falta lo siguiente:\n{puntos}\n\n"
            "Propón un plan de acción priorizado y concreto (máximo 8 pasos), con tareas sugeridas para el tablero.")[:1000]
