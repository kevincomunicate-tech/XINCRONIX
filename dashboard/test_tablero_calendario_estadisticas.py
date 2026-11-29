"""Tablero Kanban mejorado, calendario, estadísticas y sugerencias según la encuesta.

Caja blanca (funciones puras de calendario.py, estadisticas.py y sugerencias.py)
y caja negra (HTTP como lo haría una persona, por rol).
"""

import json
from datetime import date, datetime, timedelta
from unittest import mock

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from comunicacion.models import EventoCalendario, Notificacion
from cuentas.models import Usuario
from dashboard import calendario, estadisticas
from dashboard.models import (ActividadProyecto, ComentarioTarea, ElementoChecklist, Etiqueta, Evento, Proyecto,
                              ProyectoMiembro, Tarea)
from dashboard.sugerencias import pregunta_para_ia, sugerencias_para

CLAVE = "Clave$egura2026"


def cliente_de(usuario):
    c = Client()
    c.force_login(usuario)
    return c


def mover(cliente, proyecto, tarea, **cuerpo):
    return cliente.post(reverse("tarea_mover", args=[proyecto.pk, tarea.pk]), data=json.dumps(cuerpo),
                        content_type="application/json")


class Base(TestCase):
    """Proyecto grupal: Lía (líder), Edu (colaborador), Leo (solo lectura) y Ajeno (fuera)."""

    @classmethod
    def setUpTestData(cls):
        cls.lider = Usuario.objects.create_user("lia@prueba.com", CLAVE, first_name="Lía", last_name="Líder")
        cls.editor = Usuario.objects.create_user("edu@prueba.com", CLAVE, first_name="Edu", last_name="Editor")
        cls.lector = Usuario.objects.create_user("leo@prueba.com", CLAVE, first_name="Leo", last_name="Lector")
        cls.ajeno = Usuario.objects.create_user("ajeno@prueba.com", CLAVE, first_name="Ajeno", last_name="Fuera")
        cls.p = Proyecto.objects.create(nombre="Plataforma", descripcion="Proyecto de prueba", creado_por=cls.lider,
                                        modalidad=Proyecto.Modalidad.GRUPAL)
        ProyectoMiembro.objects.create(proyecto=cls.p, usuario=cls.lider, rol=ProyectoMiembro.Rol.LIDER)
        ProyectoMiembro.objects.create(proyecto=cls.p, usuario=cls.editor, rol=ProyectoMiembro.Rol.EDITOR)
        ProyectoMiembro.objects.create(proyecto=cls.p, usuario=cls.lector, rol=ProyectoMiembro.Rol.LECTOR)
        cls.otro = Proyecto.objects.create(nombre="Ajeno", descripcion="Otro proyecto", creado_por=cls.ajeno)
        ProyectoMiembro.objects.create(proyecto=cls.otro, usuario=cls.ajeno, rol=ProyectoMiembro.Rol.LIDER)

    def tarea(self, titulo="Tarea", proyecto=None, **extra):
        return Tarea.objects.create(proyecto=proyecto or self.p, titulo=titulo, **extra)


# ===========================================================================
# Tablero Kanban
# ===========================================================================

class TableroVistaTests(Base):
    def test_tarjeta_muestra_clave_etiquetas_checklist_y_comentarios(self):
        etiqueta = Etiqueta.objects.create(proyecto=self.p, nombre="frontend", color="morado")
        t = self.tarea("Pantalla de login", tipo=Tarea.Tipo.ERROR, estimacion=5, asignado_a=self.editor)
        t.etiquetas.add(etiqueta)
        ElementoChecklist.objects.create(tarea=t, texto="Diseño", hecho=True)
        ElementoChecklist.objects.create(tarea=t, texto="Código")
        ComentarioTarea.objects.create(tarea=t, autor=self.lider, contenido="¿Cómo va?")
        r = cliente_de(self.lider).get(reverse("proyecto_tablero", args=[self.p.pk]))
        self.assertContains(r, f"#{t.pk}")
        self.assertContains(r, "xp-tipo-error")
        self.assertContains(r, "frontend")
        self.assertContains(r, "1/2")
        self.assertContains(r, "5 pts")
        self.assertContains(r, reverse("tarea_detalle", args=[t.pk]))

    def test_titulos_con_html_se_escapan(self):
        self.tarea("<script>alert(1)</script>")
        r = cliente_de(self.lider).get(reverse("proyecto_tablero", args=[self.p.pk]))
        self.assertNotContains(r, "<script>alert(1)</script>", html=False)
        self.assertContains(r, "&lt;script&gt;")

    def test_columna_que_supera_el_limite_wip_se_marca(self):
        self.p.limites_wip = {"en_progreso": 1}
        self.p.save()
        self.tarea("A", estado="en_progreso")
        self.tarea("B", estado="en_progreso")
        r = cliente_de(self.lider).get(reverse("proyecto_tablero", args=[self.p.pk]))
        columna = next(c for c in r.context["columnas"] if c["estado"] == "en_progreso")
        self.assertTrue(columna["excedido"])
        self.assertContains(r, "xp-wip-excedido")

    def test_lector_ve_el_tablero_sin_controles_de_edicion(self):
        self.tarea("Leer")
        r = cliente_de(self.lector).get(reverse("proyecto_tablero", args=[self.p.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "task-status-select")
        self.assertNotContains(r, reverse("tarea_rapida", args=[self.p.pk]))

    def test_ajeno_no_ve_el_tablero(self):
        self.assertEqual(cliente_de(self.ajeno).get(reverse("proyecto_tablero", args=[self.p.pk])).status_code, 404)


class MoverYOrdenarTests(Base):
    def test_reordenar_dentro_de_la_columna(self):
        a, b, c = (self.tarea(t, orden=i) for i, t in enumerate("ABC", start=1))
        r = mover(cliente_de(self.editor), self.p, c, estado="por_hacer", orden=[c.pk, a.pk, b.pk])
        self.assertEqual(r.status_code, 200)
        orden = list(self.p.tareas.filter(estado="por_hacer").order_by("orden").values_list("titulo", flat=True))
        self.assertEqual(orden, ["C", "A", "B"])

    def test_orden_ignora_tareas_de_otros_proyectos_y_columnas(self):
        a = self.tarea("A", orden=5)
        en_progreso = self.tarea("En curso", estado="en_progreso", orden=9)
        externa = self.tarea("Externa", proyecto=self.otro, orden=7)
        r = mover(cliente_de(self.editor), self.p, a, estado="por_hacer", orden=[externa.pk, en_progreso.pk, a.pk])
        self.assertEqual(r.status_code, 200)
        externa.refresh_from_db(), en_progreso.refresh_from_db(), a.refresh_from_db()
        self.assertEqual((externa.orden, en_progreso.orden, a.orden), (7, 9, 1))

    def test_orden_invalido_se_rechaza(self):
        a = self.tarea("A")
        for orden in ("1,2", [True], ["1"], [1.5], list(range(501))):
            with self.subTest(orden=str(orden)[:20]):
                self.assertEqual(mover(cliente_de(self.editor), self.p, a, estado="hecha", orden=orden).status_code, 400)
        a.refresh_from_db()
        self.assertEqual(a.estado, "por_hacer")

    def test_cambiar_de_columna_sin_orden_la_deja_al_final(self):
        self.tarea("Ya estaba", estado="revision", orden=4)
        nueva = self.tarea("Nueva")
        mover(cliente_de(self.editor), self.p, nueva, estado="revision")
        nueva.refresh_from_db()
        self.assertEqual(nueva.orden, 5)

    def test_mover_registra_historial_y_completar_lo_distingue(self):
        t = self.tarea("Login")
        cliente = cliente_de(self.editor)
        mover(cliente, self.p, t, estado="en_progreso")
        mover(cliente, self.p, t, estado="hecha")
        tipos = list(ActividadProyecto.objects.filter(tarea=t).order_by("pk").values_list("tipo", flat=True))
        self.assertEqual(tipos, ["tarea_movida", "tarea_completada"])

    def test_mover_a_la_misma_columna_no_ensucia_el_historial(self):
        t = self.tarea("Igual")
        mover(cliente_de(self.editor), self.p, t, estado="por_hacer")
        self.assertFalse(ActividadProyecto.objects.filter(tarea=t).exists())

    def test_lector_no_puede_mover(self):
        t = self.tarea("X")
        self.assertEqual(mover(cliente_de(self.lector), self.p, t, estado="hecha").status_code, 403)


class TareaRapidaYEtiquetasTests(Base):
    def test_crear_tarea_rapida_en_una_columna(self):
        self.tarea("Primera", estado="revision", orden=3)
        r = cliente_de(self.editor).post(reverse("tarea_rapida", args=[self.p.pk]), {"titulo": "  Revisar PR  ", "estado": "revision"})
        self.assertRedirects(r, reverse("proyecto_tablero", args=[self.p.pk]))
        t = Tarea.objects.get(titulo="Revisar PR")
        self.assertEqual((t.estado, t.orden, t.creado_por), ("revision", 4, self.editor))
        self.assertTrue(ActividadProyecto.objects.filter(tarea=t, tipo="tarea_creada").exists())

    def test_tarea_rapida_sin_titulo_o_estado_invalido_no_crea_nada(self):
        cliente = cliente_de(self.editor)
        cliente.post(reverse("tarea_rapida", args=[self.p.pk]), {"titulo": "   ", "estado": "por_hacer"})
        cliente.post(reverse("tarea_rapida", args=[self.p.pk]), {"titulo": "Ok", "estado": "volando"})
        self.assertFalse(self.p.tareas.exists())

    def test_lector_no_crea_tareas_rapidas(self):
        r = cliente_de(self.lector).post(reverse("tarea_rapida", args=[self.p.pk]), {"titulo": "X", "estado": "por_hacer"})
        self.assertEqual(r.status_code, 403)

    def test_etiquetas_unicas_sin_importar_mayusculas(self):
        cliente = cliente_de(self.editor)
        cliente.post(reverse("etiqueta_crear", args=[self.p.pk]), {"nombre": "Backend", "color": "verde"})
        cliente.post(reverse("etiqueta_crear", args=[self.p.pk]), {"nombre": "  backend ", "color": "rojo"})
        self.assertEqual(list(self.p.etiquetas.values_list("nombre", "color")), [("Backend", "verde")])

    def test_no_se_borra_la_etiqueta_de_otro_proyecto(self):
        ajena = Etiqueta.objects.create(proyecto=self.otro, nombre="secreta")
        r = cliente_de(self.lider).post(reverse("etiqueta_eliminar", args=[self.p.pk, ajena.pk]))
        self.assertEqual(r.status_code, 404)
        self.assertTrue(Etiqueta.objects.filter(pk=ajena.pk).exists())

    def test_formulario_de_tarea_solo_acepta_etiquetas_del_proyecto(self):
        ajena = Etiqueta.objects.create(proyecto=self.otro, nombre="ajena")
        r = cliente_de(self.editor).post(reverse("tarea_crear", args=[self.p.pk]), {
            "titulo": "Con etiqueta ajena", "estado": "por_hacer", "prioridad": "media", "etiquetas": [ajena.pk]})
        self.assertEqual(r.status_code, 200)  # el formulario se vuelve a mostrar con error
        self.assertFalse(Tarea.objects.filter(titulo="Con etiqueta ajena").exists())

    def test_crear_tarea_con_campos_nuevos(self):
        propia = Etiqueta.objects.create(proyecto=self.p, nombre="api")
        cliente_de(self.editor).post(reverse("tarea_crear", args=[self.p.pk]), {
            "titulo": "Endpoint", "estado": "por_hacer", "prioridad": "alta", "tipo": "historia",
            "estimacion": "8", "etiquetas": [propia.pk], "bloqueada": "on"})
        t = Tarea.objects.get(titulo="Endpoint")
        self.assertEqual((t.tipo, t.estimacion, t.bloqueada), ("historia", 8, True))
        self.assertEqual(list(t.etiquetas.all()), [propia])

    def test_estimacion_fuera_de_rango_se_rechaza(self):
        r = cliente_de(self.editor).post(reverse("tarea_crear", args=[self.p.pk]), {
            "titulo": "Enorme", "estado": "por_hacer", "prioridad": "media", "estimacion": "500"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Tarea.objects.filter(titulo="Enorme").exists())

    def test_solo_el_lider_define_limites_wip(self):
        url = reverse("limites_wip", args=[self.p.pk])
        self.assertEqual(cliente_de(self.editor).post(url, {"en_progreso": "2"}).status_code, 403)
        cliente_de(self.lider).post(url, {"en_progreso": "2", "revision": "0", "por_hacer": ""})
        self.p.refresh_from_db()
        self.assertEqual(self.p.limites_wip, {"en_progreso": 2})
        self.assertIsNone(self.p.limite_wip("revision"))

    def test_limite_wip_corrupto_se_ignora(self):
        self.p.limites_wip = {"en_progreso": "tres", "revision": True, "hecha": -1}
        self.assertEqual([self.p.limite_wip(e) for e in ("en_progreso", "revision", "hecha")], [None, None, None])


class DetalleTareaTests(Base):
    def setUp(self):
        self.t = self.tarea("Integrar pagos", asignado_a=self.editor, creado_por=self.lider)

    def test_cualquiera_del_proyecto_ve_el_detalle_pero_no_un_ajeno(self):
        url = reverse("tarea_detalle", args=[self.t.pk])
        for usuario, codigo in ((self.lider, 200), (self.editor, 200), (self.lector, 200), (self.ajeno, 404)):
            with self.subTest(usuario=usuario.email):
                self.assertEqual(cliente_de(usuario).get(url).status_code, codigo)

    def test_comentar_avisa_al_responsable_y_al_creador_pero_no_al_autor(self):
        r = cliente_de(self.lector).post(reverse("comentario_crear", args=[self.t.pk]), {"contenido": "Ojo con los impuestos"})
        self.assertRedirects(r, reverse("tarea_detalle", args=[self.t.pk]))
        avisados = set(Notificacion.objects.filter(tipo="comentario").values_list("usuario__email", flat=True))
        self.assertEqual(avisados, {"edu@prueba.com", "lia@prueba.com"})
        cliente_de(self.editor).post(reverse("comentario_crear", args=[self.t.pk]), {"contenido": "Listo"})
        self.assertFalse(Notificacion.objects.filter(usuario=self.editor, texto__startswith=str(self.editor)).exists())

    def test_comentario_vacio_no_se_guarda(self):
        cliente_de(self.editor).post(reverse("comentario_crear", args=[self.t.pk]), {"contenido": "   "})
        self.assertFalse(self.t.comentarios.exists())

    def test_ajeno_no_puede_comentar(self):
        r = cliente_de(self.ajeno).post(reverse("comentario_crear", args=[self.t.pk]), {"contenido": "Hola"})
        self.assertEqual(r.status_code, 404)

    def test_borrar_comentario_solo_autor_o_lider(self):
        c = ComentarioTarea.objects.create(tarea=self.t, autor=self.lector, contenido="Mío")
        url = reverse("comentario_eliminar", args=[self.t.pk, c.pk])
        self.assertEqual(cliente_de(self.editor).post(url).status_code, 403)
        self.assertEqual(cliente_de(self.lider).post(url).status_code, 302)
        self.assertFalse(ComentarioTarea.objects.filter(pk=c.pk).exists())

    def test_checklist_completo(self):
        cliente = cliente_de(self.editor)
        cliente.post(reverse("checklist_agregar", args=[self.t.pk]), {"texto": "Crear cuenta en la pasarela"})
        cliente.post(reverse("checklist_agregar", args=[self.t.pk]), {"texto": "Probar con tarjeta de prueba"})
        item = self.t.checklist.first()
        r = cliente.post(reverse("checklist_alternar", args=[self.t.pk, item.pk]), HTTP_ACCEPT="application/json")
        self.assertEqual(r.json(), {"ok": True, "hecho": True, "hechos": 1, "total": 2})
        cliente.post(reverse("checklist_eliminar", args=[self.t.pk, item.pk]))
        self.assertEqual(list(self.t.checklist.values_list("texto", flat=True)), ["Probar con tarjeta de prueba"])

    def test_checklist_protegido(self):
        item = ElementoChecklist.objects.create(tarea=self.t, texto="Paso")
        otra = self.tarea("Otra")
        self.assertEqual(cliente_de(self.lector).post(reverse("checklist_agregar", args=[self.t.pk]), {"texto": "X"}).status_code, 403)
        # Un elemento no se puede tocar a través de otra tarea
        self.assertEqual(cliente_de(self.editor).post(reverse("checklist_alternar", args=[otra.pk, item.pk])).status_code, 404)

    def test_asignar_al_crear_y_al_editar_notifica(self):
        cliente_de(self.lider).post(reverse("tarea_crear", args=[self.p.pk]), {
            "titulo": "Nueva asignada", "estado": "por_hacer", "prioridad": "media", "asignado_a": self.editor.pk})
        self.assertTrue(Notificacion.objects.filter(usuario=self.editor, tipo="asignacion", texto__contains="Nueva asignada").exists())
        r = cliente_de(self.lider).post(reverse("tarea_editar", args=[self.t.pk]), {
            "titulo": self.t.titulo, "estado": "en_progreso", "prioridad": "media", "asignado_a": self.lector.pk})
        self.assertRedirects(r, reverse("tarea_detalle", args=[self.t.pk]))
        self.assertTrue(Notificacion.objects.filter(usuario=self.lector, tipo="asignacion").exists())
        self.assertTrue(ActividadProyecto.objects.filter(tarea=self.t, tipo="tarea_movida").exists())

    def test_asignarse_a_si_mismo_no_genera_aviso(self):
        cliente_de(self.editor).post(reverse("tarea_crear", args=[self.p.pk]), {
            "titulo": "Para mí", "estado": "por_hacer", "prioridad": "media", "asignado_a": self.editor.pk})
        self.assertFalse(Notificacion.objects.filter(usuario=self.editor).exists())


# ===========================================================================
# Calendario
# ===========================================================================

class CalendarioFuncionesTests(TestCase):
    def test_mes_desde_parametro(self):
        hoy = date(2026, 11, 29)
        self.assertEqual(calendario.mes_desde_parametro("2027-02", hoy), date(2027, 2, 1))
        for malo in (None, "", "2026-13", "abc", "2026-1-1", "99999-01", "2026-00"):
            with self.subTest(valor=malo):
                self.assertEqual(calendario.mes_desde_parametro(malo, hoy), date(2026, 11, 1))

    def test_mes_vecino_cruza_el_anio(self):
        self.assertEqual(calendario.mes_vecino(date(2026, 12, 1), 1), date(2027, 1, 1))
        self.assertEqual(calendario.mes_vecino(date(2026, 1, 1), -1), date(2025, 12, 1))

    def test_la_cuadricula_empieza_en_lunes_y_tiene_semanas_completas(self):
        semanas = calendario.construir_mes(date(2026, 11, 1), [], hoy=date(2026, 11, 29))
        self.assertTrue(all(len(s) == 7 for s in semanas))
        self.assertEqual(semanas[0][0]["fecha"].weekday(), 0)
        self.assertEqual(semanas[-1][-1]["fecha"].weekday(), 6)
        dias_hoy = [d for s in semanas for d in s if d["es_hoy"]]
        self.assertEqual([d["fecha"] for d in dias_hoy], [date(2026, 11, 29)])

    def test_evento_de_varios_dias_aparece_en_cada_dia(self):
        zona = timezone.get_current_timezone()
        evento = Evento(pk=1, titulo="Hackatón", inicia_en=timezone.make_aware(datetime(2026, 11, 27, 9), zona),
                        termina_en=timezone.make_aware(datetime(2026, 11, 29, 18), zona))
        elementos = calendario.elementos_eventos([evento], date(2026, 11, 1), date(2026, 11, 30))
        self.assertEqual([e["fecha"].day for e in elementos], [27, 28, 29])
        self.assertIsNotNone(elementos[0]["hora"])
        self.assertIsNone(elementos[1]["hora"])  # los días siguientes no repiten la hora de inicio

    def test_ics_escapa_y_pliega_lineas(self):
        zona = timezone.get_current_timezone()
        evento = Evento(pk=7, titulo="Demo; cliente, final\nlínea", descripcion="x" * 200, tipo="reunion",
                        inicia_en=timezone.make_aware(datetime(2026, 12, 1, 10), zona), enlace="https://meet.jit.si/sala")
        tarea = Tarea(pk=3, titulo="Entregar", fecha_vencimiento=date(2026, 12, 2))
        ics = calendario.generar_ics("Proyecto", eventos=[evento], tareas=[tarea])
        self.assertTrue(ics.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertIn("SUMMARY:Demo\\; cliente\\, final\\nlínea", ics)
        self.assertIn("DTSTART:20261201T150000Z", ics)  # 10:00 en Bogotá = 15:00 UTC
        self.assertIn("DTSTART;VALUE=DATE:20261202", ics)
        self.assertIn("UID:tarea-3@", ics)
        self.assertTrue(all(len(linea.encode("utf-8")) <= 75 for linea in ics.split("\r\n")))


class CalendarioVistaTests(Base):
    def setUp(self):
        self.hoy = timezone.localdate()
        self.evento = Evento.objects.create(proyecto=self.p, titulo="Sprint review", tipo="reunion",
                                            inicia_en=timezone.now() + timedelta(days=1))
        self.t = self.tarea("Entregar informe", fecha_vencimiento=self.hoy + timedelta(days=2), asignado_a=self.editor)

    def test_el_mes_muestra_eventos_y_tareas(self):
        r = cliente_de(self.lector).get(reverse("proyecto_calendario", args=[self.p.pk]))
        self.assertContains(r, "Sprint review")
        self.assertContains(r, "Entregar informe")
        titulos = [e["titulo"] for e in r.context["proximos"]]
        self.assertIn("Sprint review", titulos)

    def test_filtros_de_lo_que_se_muestra(self):
        cliente = cliente_de(self.lider)
        solo_tareas = cliente.get(reverse("proyecto_calendario", args=[self.p.pk]), {"ver": "tareas"})
        self.assertNotIn("Sprint review", [e["titulo"] for e in solo_tareas.context["proximos"]])
        mias = cliente.get(reverse("proyecto_calendario", args=[self.p.pk]), {"ver": "mias"})
        self.assertNotIn("Entregar informe", [e["titulo"] for e in mias.context["proximos"]])  # es de Edu
        invalido = cliente.get(reverse("proyecto_calendario", args=[self.p.pk]), {"ver": "<x>", "mes": "basura"})
        self.assertEqual(invalido.context["filtro"], "todo")

    def test_navegar_a_otro_mes(self):
        r = cliente_de(self.lider).get(reverse("proyecto_calendario", args=[self.p.pk]), {"mes": "2030-01"})
        self.assertEqual(r.context["mes_nombre"], "Enero 2030")
        self.assertIn("mes=2029-12", r.context["mes_anterior"])

    def test_el_dia_elegido_llena_el_formulario(self):
        r = cliente_de(self.lider).get(reverse("proyecto_calendario", args=[self.p.pk]), {"fecha": "2030-01-15"})
        self.assertEqual(r.context["form"].initial["inicia_en"], datetime(2030, 1, 15, 9, 0))

    def test_reunion_sin_enlace_recibe_sala_y_el_equipo_se_entera(self):
        r = cliente_de(self.editor).post(reverse("evento_crear", args=[self.p.pk]), {
            "titulo": "Daily", "tipo": "reunion", "inicia_en": "2030-01-15T09:00", "termina_en": "2030-01-15T09:15"})
        self.assertEqual(r.status_code, 302)
        self.assertIn("mes=2030-01", r["Location"])
        evento = Evento.objects.get(titulo="Daily")
        self.assertTrue(evento.enlace.startswith("https://meet.jit.si/Xincronix-Plataforma-"))
        avisados = set(Notificacion.objects.filter(tipo="evento").values_list("usuario__email", flat=True))
        self.assertEqual(avisados, {"lia@prueba.com", "leo@prueba.com"})
        self.assertTrue(ActividadProyecto.objects.filter(proyecto=self.p, tipo="evento").exists())

    def test_evento_sin_tipo_sigue_funcionando(self):
        cliente_de(self.editor).post(reverse("evento_crear", args=[self.p.pk]), {"titulo": "Libre", "inicia_en": "2030-01-15T09:00"})
        self.assertEqual(Evento.objects.get(titulo="Libre").tipo, "otro")

    def test_editar_y_eliminar_eventos(self):
        url = reverse("evento_editar", args=[self.p.pk, self.evento.pk])
        self.assertEqual(cliente_de(self.lector).get(url).status_code, 403)
        r = cliente_de(self.editor).post(url, {"titulo": "Sprint review v2", "tipo": "hito", "inicia_en": "2030-02-01T10:00"})
        self.assertEqual(r.status_code, 302)
        self.evento.refresh_from_db()
        self.assertEqual((self.evento.titulo, self.evento.tipo), ("Sprint review v2", "hito"))
        cliente_de(self.editor).post(reverse("evento_eliminar", args=[self.p.pk, self.evento.pk]))
        self.assertFalse(Evento.objects.filter(pk=self.evento.pk).exists())

    def test_no_se_edita_un_evento_a_traves_de_otro_proyecto(self):
        ajeno = Evento.objects.create(proyecto=self.otro, titulo="Privado", inicia_en=timezone.now())
        self.assertEqual(cliente_de(self.lider).post(reverse("evento_eliminar", args=[self.p.pk, ajeno.pk])).status_code, 404)
        self.assertTrue(Evento.objects.filter(pk=ajeno.pk).exists())

    def test_exportar_ics(self):
        r = cliente_de(self.lector).get(reverse("proyecto_calendario_ics", args=[self.p.pk]))
        self.assertEqual(r["Content-Type"], "text/calendar; charset=utf-8")
        self.assertIn("attachment", r["Content-Disposition"])
        contenido = r.content.decode()
        self.assertIn("SUMMARY:Sprint review", contenido)
        self.assertIn("SUMMARY:Vence: Entregar informe", contenido)
        self.assertEqual(cliente_de(self.ajeno).get(reverse("proyecto_calendario_ics", args=[self.p.pk])).status_code, 404)


class MiCalendarioTests(Base):
    def test_reune_mis_proyectos_mis_tareas_y_mis_notas(self):
        manana = timezone.now() + timedelta(days=1)
        Evento.objects.create(proyecto=self.p, titulo="Evento del equipo", inicia_en=manana)
        Evento.objects.create(proyecto=self.otro, titulo="Evento ajeno", inicia_en=manana)
        self.tarea("Mía", asignado_a=self.editor, fecha_vencimiento=timezone.localdate() + timedelta(days=1))
        self.tarea("De otro", asignado_a=self.lider, fecha_vencimiento=timezone.localdate() + timedelta(days=1))
        EventoCalendario.objects.create(usuario=self.editor, fecha_evento=manana, nota="Comprar café")
        EventoCalendario.objects.create(usuario=self.lider, fecha_evento=manana, nota="Nota de Lía")
        r = cliente_de(self.editor).get(reverse("mi_calendario"))
        titulos = {e["titulo"] for e in r.context["proximos"]}
        self.assertTrue({"Evento del equipo", "Mía", "Comprar café"} <= titulos)
        self.assertFalse({"Evento ajeno", "De otro", "Nota de Lía"} & titulos)

    def test_filtrar_por_proyecto_oculta_las_notas(self):
        EventoCalendario.objects.create(usuario=self.editor, fecha_evento=timezone.now() + timedelta(days=1), nota="Personal")
        r = cliente_de(self.editor).get(reverse("mi_calendario"), {"proyecto": self.p.pk})
        self.assertNotIn("Personal", {e["titulo"] for e in r.context["proximos"]})

    def test_notas_personales(self):
        cliente = cliente_de(self.editor)
        cliente.post(reverse("nota_crear"), {"fecha_evento": "2030-03-01T08:00", "nota": "  Médico  "})
        nota = EventoCalendario.objects.get(usuario=self.editor)
        self.assertEqual(nota.nota, "Médico")
        cliente.post(reverse("nota_crear"), {"fecha_evento": "2030-03-01T08:00", "nota": "   "})
        self.assertEqual(EventoCalendario.objects.filter(usuario=self.editor).count(), 1)
        self.assertEqual(cliente_de(self.lider).post(reverse("nota_eliminar", args=[nota.pk])).status_code, 404)
        cliente.post(reverse("nota_eliminar", args=[nota.pk]))
        self.assertFalse(EventoCalendario.objects.filter(pk=nota.pk).exists())

    def test_ics_personal(self):
        self.tarea("Entrega final", asignado_a=self.editor, fecha_vencimiento=timezone.localdate() + timedelta(days=3))
        r = cliente_de(self.editor).get(reverse("mi_calendario_ics"))
        self.assertIn("Entrega final", r.content.decode())

    def test_sin_sesion_va_al_login(self):
        r = Client().get(reverse("mi_calendario"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("login"), r["Location"])


# ===========================================================================
# Estadísticas
# ===========================================================================

def _tarea_falsa(creada, completada=None, estado="por_hacer", **extra):
    zona = timezone.get_current_timezone()
    t = Tarea(titulo="t", estado=estado, **extra)
    t.fecha_creacion = timezone.make_aware(datetime.combine(creada, datetime.min.time()), zona) + timedelta(hours=10)
    t.fecha_completada = (timezone.make_aware(datetime.combine(completada, datetime.min.time()), zona) + timedelta(hours=12)) if completada else None
    return t


class EstadisticasFuncionesTests(TestCase):
    hoy = date(2026, 11, 29)

    def test_burndown_cuenta_las_abiertas_cada_dia(self):
        tareas = [_tarea_falsa(date(2026, 11, 26)), _tarea_falsa(date(2026, 11, 26), date(2026, 11, 28), "hecha"),
                  _tarea_falsa(date(2026, 11, 27))]
        datos = estadisticas.burndown(tareas, self.hoy)
        self.assertEqual(datos["etiquetas"], ["26/11", "27/11", "28/11", "29/11"])
        self.assertEqual(datos["reales"], [2, 3, 2, 2])
        self.assertEqual(datos["ideal"], [])

    def test_burndown_con_fecha_de_cierre_trae_linea_ideal(self):
        tareas = [_tarea_falsa(date(2026, 11, 28)), _tarea_falsa(date(2026, 11, 28))]
        datos = estadisticas.burndown(tareas, self.hoy, fecha_fin=date(2026, 12, 2))
        self.assertEqual(len(datos["etiquetas"]), 5)
        self.assertEqual(datos["ideal"][0], 2)
        self.assertEqual(datos["ideal"][-1], 0)

    def test_linea_ideal_parte_del_alcance_aunque_las_tareas_se_creen_despues(self):
        # El proyecto empezó el 20/11 pero las tareas se crearon el 25/11: el primer día había 0 abiertas.
        tareas = [_tarea_falsa(date(2026, 11, 25)) for _ in range(4)]
        datos = estadisticas.burndown(tareas, self.hoy, fecha_inicio=date(2026, 11, 20), fecha_fin=date(2026, 12, 4))
        self.assertEqual(datos["reales"][0], 0)
        self.assertEqual(datos["ideal"][0], 4)
        self.assertEqual(datos["ideal"][-1], 0)

    def test_burndown_sin_tareas(self):
        self.assertEqual(estadisticas.burndown([], self.hoy), {"etiquetas": [], "reales": [], "ideal": []})

    def test_throughput_por_semana(self):
        tareas = [_tarea_falsa(date(2026, 11, 1), date(2026, 11, 23), "hecha"),   # lunes de esta semana
                  _tarea_falsa(date(2026, 11, 1), date(2026, 11, 29), "hecha"),   # domingo de esta semana
                  _tarea_falsa(date(2026, 11, 1), date(2026, 11, 20), "hecha")]   # semana anterior
        datos = estadisticas.throughput(tareas, self.hoy, semanas=3)
        self.assertEqual(datos["etiquetas"], ["09/11", "16/11", "23/11"])
        self.assertEqual(datos["valores"], [0, 1, 2])

    def test_pronostico(self):
        self.assertIsNone(estadisticas.pronostico(5, 0, self.hoy)["fecha"])
        a_tiempo = estadisticas.pronostico(7, 14, self.hoy, fecha_fin=date(2026, 12, 31))
        self.assertEqual((a_tiempo["dias"], a_tiempo["velocidad"]), (7, 7.0))
        self.assertLessEqual(a_tiempo["retraso"], 0)
        tarde = estadisticas.pronostico(14, 7, self.hoy, fecha_fin=date(2026, 12, 1))
        self.assertEqual(tarde["fecha"], date(2026, 12, 27))
        self.assertEqual(tarde["retraso"], 26)
        self.assertEqual(estadisticas.pronostico(0, 3, self.hoy)["dias"], 0)

    def test_salud(self):
        self.assertEqual(estadisticas.salud(0, 0, 0, 0, 0, False, None)["nivel"], "sin_datos")
        self.assertEqual(estadisticas.salud(10, 5, 0, 0, 0, True, None)["nivel"], "saludable")
        en_riesgo = estadisticas.salud(10, 5, 5, 3, 5, True, 30)
        self.assertEqual(en_riesgo["nivel"], "riesgo")
        self.assertEqual(len(en_riesgo["motivos"]), 4)

    def test_escapar_celda_evita_formulas(self):
        self.assertEqual([estadisticas.escapar_celda(v) for v in ("=SUMA(A1)", "+1", "-1", "@x", "Normal", 5)],
                         ["'=SUMA(A1)", "'+1", "'-1", "'@x", "Normal", "5"])


class EstadisticasVistaTests(Base):
    def test_pagina_con_kpis_carga_y_graficas(self):
        self.tarea("Hecha", estado="hecha", asignado_a=self.editor, estimacion=3)
        self.tarea("Abierta", asignado_a=self.editor, estimacion=5, fecha_vencimiento=timezone.localdate() - timedelta(days=1))
        self.tarea("Sin dueño", bloqueada=True)
        r = cliente_de(self.lector).get(reverse("proyecto_analytics", args=[self.p.pk]))
        stats = r.context["stats"]
        self.assertEqual((stats["total"], stats["hechas"], stats["vencidas"], stats["bloqueadas"]), (3, 1, 1, 1))
        self.assertEqual((stats["puntos_hechos"], stats["puntos_total"]), (3, 8))
        fila_edu = next(f for f in stats["carga"] if f["persona"] == self.editor)
        self.assertEqual((fila_edu["abiertas"], fila_edu["hechas"], fila_edu["vencidas"]), (1, 1, 1))
        self.assertEqual(stats["carga"][-1]["persona"], None)  # «Sin asignar» va al final
        self.assertContains(r, 'id="datosGraficas"')
        self.assertEqual((r.context["total"], r.context["hechas"], r.context["avance"]), (3, 1, 33))

    def test_proyecto_sin_tareas(self):
        r = cliente_de(self.lider).get(reverse("proyecto_analytics", args=[self.p.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["stats"]["salud"]["nivel"], "sin_datos")

    def test_exportar_csv(self):
        self.tarea("=HYPERLINK(\"http://malo\")", asignado_a=self.editor)
        r = cliente_de(self.lector).get(reverse("proyecto_exportar_tareas", args=[self.p.pk]))
        contenido = r.content.decode("utf-8")
        self.assertTrue(contenido.startswith("﻿Clave,Título"))
        self.assertIn("'=HYPERLINK", contenido)
        self.assertIn("Edu Editor", contenido)
        self.assertEqual(cliente_de(self.ajeno).get(reverse("proyecto_exportar_tareas", args=[self.p.pk])).status_code, 404)


# ===========================================================================
# Sugerencias según la encuesta
# ===========================================================================

class SugerenciasTests(Base):
    def claves(self, proyecto):
        return [s.clave for s in sugerencias_para(proyecto)]

    def test_proyecto_vacio_pide_tareas_primero(self):
        sugerencias = sugerencias_para(self.otro)
        self.assertEqual(sugerencias[0].nivel, "alta")
        self.assertIn("sin_tareas", [s.clave for s in sugerencias])

    def test_grupal_sin_equipo_pide_invitar(self):
        solo = Proyecto.objects.create(nombre="Solo", descripcion="x", creado_por=self.ajeno, modalidad="grupal")
        self.assertIn("invitar_equipo", self.claves(solo))
        self.assertNotIn("invitar_equipo", self.claves(self.p))  # Plataforma ya tiene equipo

    def test_educativo_sin_supervisor_ni_entregas(self):
        p = Proyecto.objects.create(nombre="Tesis", descripcion="x", creado_por=self.ajeno, finalidad="educativo")
        claves = self.claves(p)
        self.assertTrue({"sin_supervisor", "sin_contexto", "sin_entregas"} <= set(claves))

    def test_scrum_sin_estimar_ni_ceremonias(self):
        self.p.metodologia = "scrum"
        self.p.save()
        self.tarea("A"), self.tarea("B")
        self.assertTrue({"sin_estimacion", "sin_ceremonias"} <= set(self.claves(self.p)))
        Evento.objects.create(proyecto=self.p, titulo="Daily", tipo="reunion", inicia_en=timezone.now())
        Tarea.objects.filter(proyecto=self.p).update(estimacion=3)
        self.assertFalse({"sin_estimacion", "sin_ceremonias"} & set(self.claves(self.p)))

    def test_despliegue_sin_tareas_de_despliegue(self):
        self.p.finalidad = "despliegue"
        self.p.save()
        self.tarea("Login")
        self.assertIn("sin_despliegue", self.claves(self.p))
        self.tarea("Configurar pipeline CI/CD")
        self.assertNotIn("sin_despliegue", self.claves(self.p))

    def test_vencidas_y_sin_responsable(self):
        self.tarea("Atrasada", fecha_vencimiento=timezone.localdate() - timedelta(days=3))
        self.assertTrue({"vencidas", "sin_responsable"} <= set(self.claves(self.p)))

    def test_orden_por_importancia_y_pregunta_acotada(self):
        sugerencias = sugerencias_para(self.otro)
        niveles = [s.nivel for s in sugerencias]
        self.assertEqual(niveles, sorted(niveles, key={"alta": 0, "media": 1, "baja": 2}.get))
        self.assertLessEqual(len(pregunta_para_ia(self.otro, sugerencias)), 1000)

    @override_settings(GEMINI_API_KEY="")
    def test_resumen_muestra_las_sugerencias(self):
        r = cliente_de(self.lider).get(reverse("proyecto_detalle", args=[self.p.pk]))
        self.assertContains(r, "Lo que le falta a tu proyecto")
        self.assertContains(r, "Configurar el asistente IA")

    @override_settings(GEMINI_API_KEY="clave-falsa", GEMINI_MODEL="modelo-prueba", GEMINI_MODEL_RESPALDO="")
    def test_boton_de_plan_con_ia_envia_el_diagnostico_al_asistente(self):
        cache.clear()
        r = cliente_de(self.lider).get(reverse("proyecto_detalle", args=[self.p.pk]))
        self.assertContains(r, "Pedir a la IA un plan con esto")
        pregunta = r.context["pregunta_ia"]
        respuesta = mock.Mock(status_code=200)
        respuesta.json.return_value = {"candidates": [{"content": {"parts": [{"text": "TÍTULO: Plan\n1. Crear tareas"}]}}]}
        with mock.patch("dashboard.gemini.requests.post", return_value=respuesta) as llamada:
            r = cliente_de(self.lider).post(reverse("proyecto_asistente", args=[self.p.pk]) + "?nuevo=1", {"pregunta": pregunta})
        self.assertEqual(r.status_code, 302)
        enviado = llamada.call_args.kwargs["json"]["contents"][-1]["parts"][0]["text"]
        self.assertIn("le falta lo siguiente", enviado)


class MonitoreoCorregidoTests(TestCase):
    """Antes el monitoreo buscaba tareas con estado «completada», que no existe (es «hecha»)."""

    def test_tarjeta_y_alerta_de_tareas_usan_el_estado_real(self):
        superusuario = Usuario.objects.create_superuser("admin@prueba.com", CLAVE, first_name="Ad", last_name="Min")
        lider = Usuario.objects.create_user("x@prueba.com", CLAVE, first_name="X", last_name="Y")
        p = Proyecto.objects.create(nombre="P", descripcion="d", creado_por=lider)
        ayer = timezone.localdate() - timedelta(days=1)
        Tarea.objects.create(proyecto=p, titulo="Hecha y vencida", estado="hecha", fecha_vencimiento=ayer)
        Tarea.objects.create(proyecto=p, titulo="Abierta y vencida", fecha_vencimiento=ayer)
        r = cliente_de(superusuario).get(reverse("administracion:monitoreo"))
        tarjeta = next(t for t in r.context["tarjetas"] if t["texto"] == "Tareas")
        self.assertEqual(tarjeta["detalle_total"], 1)
        alerta = next(a for a in r.context["alertas"] if a["texto"] == "Tareas vencidas sin terminar")
        self.assertEqual(alerta["total"], 1)

    def test_los_mensajes_privados_no_se_abren_fila_por_fila(self):
        superusuario = Usuario.objects.create_superuser("admin@prueba.com", CLAVE, first_name="Ad", last_name="Min")
        cliente = cliente_de(superusuario)
        for modelo in ("mensaje", "mensajeproyecto"):
            with self.subTest(modelo=modelo):
                r = cliente.get(reverse("administracion:monitoreo_tabla", args=["comunicacion", modelo]))
                self.assertEqual(r.status_code, 404)
