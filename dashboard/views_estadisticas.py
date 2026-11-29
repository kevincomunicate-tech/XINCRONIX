"""Página de estadísticas del proyecto y exportación de tareas a CSV."""

import csv

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render

from . import estadisticas
from .views import _proyecto


@login_required
def proyecto_analytics(request, pk):
    proyecto, permisos = _proyecto(request, pk)
    datos = estadisticas.calcular(proyecto)
    graficas = {
        "burndown": datos["burndown"], "throughput": datos["throughput"],
        "estados": {"etiquetas": [e["nombre"] for e in datos["por_estado"]], "valores": [e["total"] for e in datos["por_estado"]]},
        "prioridades": {"etiquetas": [e["nombre"] for e in datos["por_prioridad"]], "valores": [e["total"] for e in datos["por_prioridad"]]},
    }
    return render(request, "dashboard/proyectos/analytics.html", {
        "proyecto": proyecto, "permisos": permisos, "stats": datos, "graficas": graficas,
        # Nombres que ya usaban la plantilla y las pruebas anteriores
        "total": datos["total"], "hechas": datos["hechas"], "vencidas": datos["vencidas"],
        "estados": datos["por_estado"], "avance": datos["avance"],
        "actividad_reciente": proyecto.actividad.select_related("usuario")[:10],
    })


@login_required
def proyecto_exportar_tareas(request, pk):
    proyecto, _ = _proyecto(request, pk)
    respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = f'attachment; filename="tareas-proyecto-{proyecto.pk}.csv"'
    respuesta.write("﻿")  # BOM: Excel abre bien las tildes
    escritor = csv.writer(respuesta)
    for fila in estadisticas.filas_csv(proyecto):
        escritor.writerow([estadisticas.escapar_celda(valor) for valor in fila])
    return respuesta
