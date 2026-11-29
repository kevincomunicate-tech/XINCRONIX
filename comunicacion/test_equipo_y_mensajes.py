"""Comunicación del equipo: chat del proyecto, mensajes directos, videollamadas y notificaciones.

Incluye pruebas adversarias: escribir donde no se debe, leer chats ajenos,
saltarse la regla de «solo contactos», inyectar HTML y redirecciones abiertas.
"""

from datetime import timedelta

from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from comunicacion.context_processors import Contador
from comunicacion.models import Mensaje, MensajeProyecto, Notificacion, Reunion
from comunicacion.videollamadas import nueva_sala
from cuentas.models import Usuario
from dashboard.models import Proyecto, ProyectoMiembro

CLAVE = "Clave$egura2026"


def cliente_de(usuario):
    c = Client()
    c.force_login(usuario)
    return c


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.lider = Usuario.objects.create_user("lia@prueba.com", CLAVE, first_name="Lía", last_name="Líder")
        cls.editor = Usuario.objects.create_user("edu@prueba.com", CLAVE, first_name="Edu", last_name="Editor")
        cls.lector = Usuario.objects.create_user("leo@prueba.com", CLAVE, first_name="Leo", last_name="Lector")
        cls.ajeno = Usuario.objects.create_user("ajeno@prueba.com", CLAVE, first_name="Ajeno", last_name="Fuera")
        cls.admin = Usuario.objects.create_superuser("admin@prueba.com", CLAVE, first_name="Ad", last_name="Min")
        cls.p = Proyecto.objects.create(nombre="Plataforma Ñandú", descripcion="d", creado_por=cls.lider, modalidad="grupal")
        for usuario, rol in ((cls.lider, "lider"), (cls.editor, "editor"), (cls.lector, "lector")):
            ProyectoMiembro.objects.create(proyecto=cls.p, usuario=usuario, rol=rol)
        cls.individual = Proyecto.objects.create(nombre="Solo", descripcion="d", creado_por=cls.lider)
        ProyectoMiembro.objects.create(proyecto=cls.individual, usuario=cls.lider, rol="lider")


class ChatEquipoTests(Base):
    def url(self, nombre, *args):
        return reverse(nombre, args=[self.p.pk, *args])

    def test_integrantes_escriben_y_leen(self):
        for usuario in (self.lider, self.editor, self.lector):
            with self.subTest(usuario=usuario.email):
                r = cliente_de(usuario).post(self.url("equipo_enviar"), {"contenido": f"Hola de {usuario.first_name}"})
                self.assertEqual(r.status_code, 302)
        r = cliente_de(self.editor).get(self.url("proyecto_equipo"))
        self.assertContains(r, "Hola de Leo")
        self.assertTrue(r.context["puede_escribir"])

    def test_envio_por_json(self):
        r = cliente_de(self.editor).post(self.url("equipo_enviar"), {"contenido": "  Rápido  "}, HTTP_ACCEPT="application/json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["mensaje"]["contenido"], "Rápido")
        self.assertTrue(r.json()["mensaje"]["propio"])
        vacio = cliente_de(self.editor).post(self.url("equipo_enviar"), {"contenido": "   "}, HTTP_ACCEPT="application/json")
        self.assertEqual(vacio.status_code, 400)

    def test_mensaje_largo_se_recorta(self):
        cliente_de(self.editor).post(self.url("equipo_enviar"), {"contenido": "x" * 5000})
        self.assertEqual(len(MensajeProyecto.objects.get().contenido), 2000)

    def test_consulta_de_nuevos_mensajes(self):
        viejo = MensajeProyecto.objects.create(proyecto=self.p, autor=self.lider, contenido="Viejo")
        MensajeProyecto.objects.create(proyecto=self.p, autor=self.editor, contenido="Nuevo")
        r = cliente_de(self.lider).get(self.url("equipo_mensajes"), {"despues": viejo.pk})
        mensajes = r.json()["mensajes"]
        self.assertEqual([m["contenido"] for m in mensajes], ["Nuevo"])
        self.assertFalse(mensajes[0]["propio"])
        self.assertIsNone(r.json()["llamada"])
        for malo in ("-1", "abc", "1" * 30, "١٢"):
            with self.subTest(despues=malo):
                self.assertEqual(cliente_de(self.lider).get(self.url("equipo_mensajes"), {"despues": malo}).status_code, 404)

    def test_html_del_chat_se_escapa(self):
        MensajeProyecto.objects.create(proyecto=self.p, autor=self.editor, contenido="<img src=x onerror=alert(1)>")
        r = cliente_de(self.lider).get(self.url("proyecto_equipo"))
        self.assertNotContains(r, "<img src=x onerror=alert(1)>", html=False)
        self.assertContains(r, "&lt;img src=x onerror=alert(1)&gt;")

    def test_ajeno_no_lee_ni_escribe(self):
        cliente = cliente_de(self.ajeno)
        self.assertEqual(cliente.get(self.url("proyecto_equipo")).status_code, 404)
        self.assertEqual(cliente.get(self.url("equipo_mensajes")).status_code, 404)
        self.assertEqual(cliente.post(self.url("equipo_enviar"), {"contenido": "intruso"}).status_code, 404)
        self.assertFalse(MensajeProyecto.objects.exists())

    def test_administrador_lee_pero_no_participa(self):
        cliente = cliente_de(self.admin)
        r = cliente.get(self.url("proyecto_equipo"))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.context["puede_escribir"])
        self.assertEqual(cliente.post(self.url("equipo_enviar"), {"contenido": "Hola"}).status_code, 403)

    def test_proyecto_individual_no_tiene_chat(self):
        cliente = cliente_de(self.lider)
        r = cliente.get(reverse("proyecto_equipo", args=[self.individual.pk]))
        self.assertContains(r, "Este proyecto es individual")
        self.assertEqual(cliente.post(reverse("equipo_enviar", args=[self.individual.pk]), {"contenido": "x"}).status_code, 403)
        self.assertEqual(cliente.post(reverse("equipo_llamada", args=[self.individual.pk])).status_code, 403)

    def test_solo_post(self):
        self.assertEqual(cliente_de(self.lider).get(self.url("equipo_enviar")).status_code, 405)
        self.assertEqual(cliente_de(self.lider).get(self.url("equipo_llamada")).status_code, 405)


class LlamadasTests(Base):
    def test_iniciar_llamada_del_equipo(self):
        r = cliente_de(self.editor).post(reverse("equipo_llamada", args=[self.p.pk]))
        llamada = Reunion.objects.get()
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], llamada.enlace)
        self.assertTrue(llamada.enlace.startswith("https://meet.jit.si/Xincronix-Plataforma-Nandu-"))
        self.assertEqual((llamada.estado, llamada.organizador, llamada.proyecto), ("en_curso", self.editor, self.p))
        aviso = MensajeProyecto.objects.get(tipo="llamada")
        self.assertEqual(aviso.enlace, llamada.enlace)
        avisados = set(Notificacion.objects.filter(tipo="llamada").values_list("usuario__email", flat=True))
        self.assertEqual(avisados, {"lia@prueba.com", "leo@prueba.com"})
        estado = cliente_de(self.lider).get(reverse("equipo_mensajes", args=[self.p.pk])).json()["llamada"]
        self.assertEqual(estado["enlace"], llamada.enlace)

    def test_segunda_persona_se_une_a_la_misma_llamada(self):
        cliente_de(self.editor).post(reverse("equipo_llamada", args=[self.p.pk]))
        r = cliente_de(self.lector).post(reverse("equipo_llamada", args=[self.p.pk]))
        self.assertEqual(Reunion.objects.count(), 1)
        self.assertEqual(r["Location"], Reunion.objects.get().enlace)

    def test_una_llamada_vieja_no_se_reutiliza(self):
        Reunion.objects.create(nombre="Vieja", enlace="https://meet.jit.si/vieja", fecha=timezone.now() - timedelta(hours=5),
                               estado="en_curso", proyecto=self.p, organizador=self.lider)
        r = cliente_de(self.editor).post(reverse("equipo_llamada", args=[self.p.pk]))
        self.assertNotEqual(r["Location"], "https://meet.jit.si/vieja")

    def test_terminar_llamada(self):
        cliente_de(self.editor).post(reverse("equipo_llamada", args=[self.p.pk]))
        llamada = Reunion.objects.get()
        url = reverse("equipo_llamada_finalizar", args=[self.p.pk, llamada.pk])
        self.assertEqual(cliente_de(self.lector).post(url).status_code, 403)
        self.assertEqual(cliente_de(self.lider).post(url).status_code, 302)  # el líder puede
        llamada.refresh_from_db()
        self.assertEqual(llamada.estado, "finalizada")
        self.assertEqual(cliente_de(self.lider).post(url).status_code, 404)  # ya no está en curso

    @override_settings(VIDEOLLAMADAS_URL_BASE="https://meet.ejemplo.org/")
    def test_servidor_de_videollamadas_configurable(self):
        sala = nueva_sala("Mi Proyecto ¡Ñ!")
        self.assertTrue(sala.startswith("https://meet.ejemplo.org/Xincronix-Mi-Proyecto-N-"))
        self.assertNotEqual(sala, nueva_sala("Mi Proyecto ¡Ñ!"))  # parte aleatoria: no se adivina


class MensajesDirectosTests(Base):
    def test_conversacion_entre_integrantes(self):
        r = cliente_de(self.editor).post(reverse("conversacion", args=[self.lector.pk]), {"contenido": "¿Revisas mi PR?"})
        self.assertEqual(r.status_code, 302)
        mensaje = Mensaje.objects.get()
        self.assertEqual((mensaje.remitente, mensaje.destinatario, mensaje.leido), (self.editor, self.lector, False))
        r = cliente_de(self.lector).get(reverse("conversacion", args=[self.editor.pk]))
        self.assertContains(r, "¿Revisas mi PR?")
        mensaje.refresh_from_db()
        self.assertTrue(mensaje.leido)

    def test_una_notificacion_sin_leer_por_conversacion(self):
        cliente = cliente_de(self.editor)
        for texto in ("uno", "dos", "tres"):
            cliente.post(reverse("conversacion", args=[self.lector.pk]), {"contenido": texto})
        self.assertEqual(Notificacion.objects.filter(usuario=self.lector, tipo="mensaje").count(), 1)

    def test_no_se_escribe_a_quien_no_comparte_proyecto(self):
        r = cliente_de(self.editor).post(reverse("conversacion", args=[self.ajeno.pk]), {"contenido": "spam"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(cliente_de(self.editor).get(reverse("conversacion", args=[self.ajeno.pk])).status_code, 404)
        self.assertFalse(Mensaje.objects.exists())

    def test_no_se_escribe_a_si_mismo_ni_a_inexistentes(self):
        cliente = cliente_de(self.editor)
        self.assertEqual(cliente.get(reverse("conversacion", args=[self.editor.pk])).status_code, 404)
        self.assertEqual(cliente.post(reverse("conversacion", args=[999999]), {"contenido": "x"}).status_code, 404)

    def test_al_salir_del_proyecto_se_lee_pero_no_se_escribe(self):
        Mensaje.objects.create(remitente=self.lector, destinatario=self.editor, contenido="Historial")
        ProyectoMiembro.objects.filter(proyecto=self.p, usuario=self.lector).delete()
        r = cliente_de(self.editor).get(reverse("conversacion", args=[self.lector.pk]))
        self.assertContains(r, "Historial")
        self.assertFalse(r.context["puede_escribir"])
        self.assertEqual(cliente_de(self.editor).post(reverse("conversacion", args=[self.lector.pk]), {"contenido": "x"}).status_code, 403)

    def test_supervisor_es_contacto(self):
        profe = Usuario.objects.create_user("profe@prueba.com", CLAVE, first_name="Profe", last_name="Sor", rol="supervisor")
        self.p.supervisor = profe
        self.p.save()
        r = cliente_de(profe).post(reverse("conversacion", args=[self.editor.pk]), {"contenido": "Buen avance"})
        self.assertEqual(r.status_code, 302)

    def test_consulta_de_nuevos_y_marca_leidos(self):
        primero = Mensaje.objects.create(remitente=self.editor, destinatario=self.lector, contenido="1")
        segundo = Mensaje.objects.create(remitente=self.editor, destinatario=self.lector, contenido="2")
        r = cliente_de(self.lector).get(reverse("conversacion_nuevos", args=[self.editor.pk]), {"despues": primero.pk})
        self.assertEqual([m["contenido"] for m in r.json()["mensajes"]], ["2"])
        segundo.refresh_from_db()
        self.assertTrue(segundo.leido)
        primero.refresh_from_db()
        self.assertFalse(primero.leido)  # no llegó en esta consulta

    def test_html_en_mensajes_directos_se_escapa(self):
        Mensaje.objects.create(remitente=self.editor, destinatario=self.lector, contenido="<b>negrita</b> https://ejemplo.com")
        r = cliente_de(self.lector).get(reverse("conversacion", args=[self.editor.pk]))
        self.assertContains(r, "&lt;b&gt;negrita&lt;/b&gt;")
        self.assertContains(r, 'href="https://ejemplo.com"')

    def test_bandeja(self):
        Mensaje.objects.create(remitente=self.editor, destinatario=self.lector, contenido="Hola Leo")
        r = cliente_de(self.lector).get(reverse("bandeja"))
        conversaciones = r.context["conversaciones"]
        self.assertEqual([(c["persona"], c["sin_leer"]) for c in conversaciones], [(self.editor, 1)])
        self.assertIn(self.lider, r.context["sin_conversacion"])
        self.assertNotIn(self.ajeno, r.context["sin_conversacion"])
        self.assertContains(r, 'class="xp-badge-menu"')  # contador de no leídos en el menú

    def test_llamada_directa(self):
        r = cliente_de(self.editor).post(reverse("llamada_directa", args=[self.lider.pk]))
        sala = r["Location"]
        self.assertTrue(sala.startswith("https://meet.jit.si/"))
        self.assertIn(sala, Mensaje.objects.get(destinatario=self.lider).contenido)
        self.assertTrue(Notificacion.objects.filter(usuario=self.lider, tipo="llamada").exists())
        self.assertEqual(cliente_de(self.editor).post(reverse("llamada_directa", args=[self.ajeno.pk])).status_code, 403)


class NotificacionesTests(Base):
    def test_abrir_marca_leida_y_lleva_al_destino(self):
        n = Notificacion.objects.create(usuario=self.editor, tipo="asignacion", texto="Te asignaron algo", url="/app/tareas/")
        r = cliente_de(self.editor).get(reverse("notificacion_abrir", args=[n.pk]))
        self.assertRedirects(r, "/app/tareas/", fetch_redirect_response=False)
        n.refresh_from_db()
        self.assertTrue(n.leida)

    def test_nunca_redirige_fuera_del_sitio(self):
        for url in ("https://malo.com", "//malo.com", "/\\malo.com", "javascript:alert(1)"):
            with self.subTest(url=url):
                n = Notificacion.objects.create(usuario=self.editor, tipo="mensaje", texto="x", url=url)
                r = cliente_de(self.editor).get(reverse("notificacion_abrir", args=[n.pk]))
                self.assertEqual(r["Location"], reverse("notificaciones"))

    def test_notificacion_ajena(self):
        n = Notificacion.objects.create(usuario=self.lider, tipo="mensaje", texto="privada")
        self.assertEqual(cliente_de(self.editor).get(reverse("notificacion_abrir", args=[n.pk])).status_code, 404)
        n.refresh_from_db()
        self.assertFalse(n.leida)

    def test_marcar_todas_y_contador_de_la_campana(self):
        for i in range(3):
            Notificacion.objects.create(usuario=self.editor, tipo="evento", texto=f"Aviso {i}")
        cliente = cliente_de(self.editor)
        r = cliente.get(reverse("notificaciones"))
        self.assertContains(r, 'class="xnx-notif-num">3<', html=False)
        cliente.post(reverse("notificaciones_leer_todas"))
        self.assertFalse(Notificacion.objects.filter(usuario=self.editor, leida=False).exists())
        self.assertNotContains(cliente.get(reverse("notificaciones")), 'class="xnx-notif-num"')

    def test_avisar_ignora_al_autor_inactivos_y_vacios(self):
        inactivo = Usuario.objects.create_user("off@prueba.com", CLAVE, first_name="Off", last_name="Line", is_active=False)
        creadas = Notificacion.avisar([self.lider, self.editor, inactivo, None], "evento", "Hola", excepto=self.lider)
        self.assertEqual([n.usuario for n in creadas], [self.editor])

    def test_contador_perezoso(self):
        llamadas = []
        contador = Contador(lambda: llamadas.append(1) or 4)
        self.assertEqual(llamadas, [])  # no consulta hasta usarse
        self.assertEqual((int(contador), str(contador), bool(contador), contador == 4), (4, "4", True, True))
        self.assertEqual(len(llamadas), 1)  # y consulta una sola vez
        self.assertFalse(Contador(lambda: 0))

    def test_paginas_de_comunicacion_exigen_sesion(self):
        for url in (reverse("bandeja"), reverse("notificaciones"), reverse("proyecto_equipo", args=[self.p.pk])):
            with self.subTest(url=url):
                r = Client().get(url)
                self.assertEqual(r.status_code, 302)
                self.assertIn(reverse("login"), r["Location"])
