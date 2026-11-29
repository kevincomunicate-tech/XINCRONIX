/* Chat de Xincronix (equipo del proyecto y mensajes directos).
   - Envía sin recargar la página (si falla JavaScript, el formulario funciona igual).
   - Consulta mensajes nuevos cada pocos segundos; más lento si la pestaña está oculta.
   - Todo el texto se inserta como texto (textContent): nunca se interpreta como HTML. */
(function () {
  'use strict';
  var chat = document.querySelector('[data-chat]');
  if (!chat) return;
  var lista = chat.querySelector('[data-chat-lista]');
  var form = chat.querySelector('[data-chat-form]');
  var ultimo = parseInt(chat.dataset.ultimo || '0', 10);
  var urlNuevos = chat.dataset.urlNuevos;
  var banner = document.querySelector('[data-llamada-banner]');
  var cargando = false;

  function token() {
    var m = document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function textoConEnlaces(contenedor, texto) {
    var partes = texto.split(/(https?:\/\/[^\s<>"']+)/g);
    partes.forEach(function (parte) {
      if (/^https?:\/\//.test(parte)) {
        var a = document.createElement('a');
        a.href = parte; a.textContent = parte; a.target = '_blank'; a.rel = 'noopener noreferrer';
        contenedor.appendChild(a);
      } else if (parte) {
        contenedor.appendChild(document.createTextNode(parte));
      }
    });
  }

  function pintar(m) {
    if (lista.querySelector('[data-id="' + m.id + '"]')) return;
    var vacio = lista.querySelector('[data-chat-vacio]');
    if (vacio) vacio.remove();
    var fila = document.createElement('div');
    fila.className = 'xp-msg' + (m.propio ? ' propio' : '') + (m.tipo && m.tipo !== 'normal' ? ' xp-msg-' + m.tipo : '');
    fila.dataset.id = m.id;
    if (m.tipo && m.tipo !== 'normal') {
      var aviso = document.createElement('div');
      aviso.className = 'xp-msg-aviso';
      var icono = document.createElement('i');
      icono.className = 'bi ' + (m.tipo === 'llamada' ? 'bi-camera-video' : 'bi-info-circle') + ' me-1';
      aviso.appendChild(icono);
      aviso.appendChild(document.createTextNode(m.contenido + ' '));
      if (m.enlace) {
        var unirse = document.createElement('a');
        unirse.href = m.enlace; unirse.target = '_blank'; unirse.rel = 'noopener noreferrer';
        unirse.className = 'btn btn-success btn-sm ms-1'; unirse.textContent = 'Unirse';
        aviso.appendChild(unirse);
      }
      var horaAviso = document.createElement('span');
      horaAviso.className = 'xp-msg-hora ms-2'; horaAviso.textContent = m.hora;
      aviso.appendChild(horaAviso);
      fila.appendChild(aviso);
    } else {
      if (!m.propio && m.iniciales) {
        var avatar = document.createElement('div');
        avatar.className = 'xp-avatar-mini'; avatar.textContent = m.iniciales; avatar.title = m.autor;
        fila.appendChild(avatar);
      }
      var burbuja = document.createElement('div');
      burbuja.className = 'xp-burbuja';
      if (!m.propio && m.autor && chat.dataset.modo === 'equipo') {
        var autor = document.createElement('div');
        autor.className = 'xp-msg-autor'; autor.textContent = m.autor;
        burbuja.appendChild(autor);
      }
      var cuerpo = document.createElement('div');
      cuerpo.className = 'xp-msg-texto';
      textoConEnlaces(cuerpo, m.contenido);
      burbuja.appendChild(cuerpo);
      var hora = document.createElement('div');
      hora.className = 'xp-msg-hora'; hora.textContent = m.hora;
      burbuja.appendChild(hora);
      fila.appendChild(burbuja);
    }
    lista.appendChild(fila);
    if (m.id > ultimo) ultimo = m.id;
  }

  function alFinal() { lista.scrollTop = lista.scrollHeight; }
  function cercaDelFinal() { return lista.scrollHeight - lista.scrollTop - lista.clientHeight < 120; }

  function actualizarBanner(llamada) {
    if (!banner) return;
    banner.hidden = !llamada;
    if (llamada) {
      var enlace = banner.querySelector('[data-llamada-enlace]');
      if (enlace) enlace.href = llamada.enlace;
      var quien = banner.querySelector('[data-llamada-quien]');
      if (quien) quien.textContent = llamada.organizador;
    }
  }

  function consultar() {
    if (cargando || !urlNuevos) return;
    cargando = true;
    var bajar = cercaDelFinal();
    fetch(urlNuevos + '?despues=' + ultimo, {credentials: 'same-origin', headers: {'Accept': 'application/json'}})
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (datos) {
        (datos.mensajes || []).forEach(pintar);
        if ('llamada' in datos) actualizarBanner(datos.llamada);
        if (bajar && (datos.mensajes || []).length) alFinal();
      })
      .catch(function () { /* sin red: se reintenta en la próxima vuelta */ })
      .finally(function () { cargando = false; });
  }

  if (form) {
    var campo = form.querySelector('textarea, input[name="contenido"]');
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var texto = (campo.value || '').trim();
      if (!texto) return;
      var boton = form.querySelector('button[type="submit"], button:not([type])');
      if (boton) boton.disabled = true;
      fetch(form.action, {
        method: 'POST', credentials: 'same-origin',
        headers: {'X-CSRFToken': token(), 'Accept': 'application/json'},
        body: new FormData(form)
      }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (datos) { campo.value = ''; pintar(datos.mensaje); alFinal(); })
        .catch(function () { window.alert('No se pudo enviar el mensaje. Revisa tu conexión e inténtalo de nuevo.'); })
        .finally(function () { if (boton) boton.disabled = false; campo.focus(); });
    });
    // Enter envía; Shift+Enter hace salto de línea
    campo.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', {cancelable: true})); }
    });
  }

  alFinal();
  (function bucle() {
    setTimeout(function () { consultar(); bucle(); }, document.hidden ? 15000 : 4000);
  })();
})();
