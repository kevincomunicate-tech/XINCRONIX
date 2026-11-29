/* Tablero Kanban de Xincronix
   - Arrastrar tarjetas entre columnas y reordenarlas dentro de la misma columna.
   - Cambiar de estado con el selector (accesible con teclado).
   - Filtros en el navegador; se guardan en la URL para compartir la vista.
   - Contadores y límites WIP actualizados al instante. */
(function () {
  'use strict';
  var tablero = document.querySelector('.kanban');
  if (!tablero) return;
  var editable = tablero.dataset.editable === '1';
  var yo = tablero.dataset.yo;
  var arrastrada = null;

  function token() {
    var m = document.cookie.match(/(?:^|; )csrftoken=([^;]*)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function actualizarColumnas() {
    tablero.querySelectorAll('.kanban-column').forEach(function (columna) {
      var tarjetas = columna.querySelectorAll('.task-card').length;
      var contador = columna.querySelector('[data-contador]');
      if (contador) contador.textContent = tarjetas;
      var limite = parseInt(columna.dataset.limite || '0', 10);
      columna.classList.toggle('xp-wip-excedido', limite > 0 && tarjetas > limite);
      var vacio = columna.querySelector('.kanban-empty');
      if (vacio) vacio.hidden = tarjetas > 0;
    });
  }

  function ordenDe(columna) {
    return Array.prototype.map.call(columna.querySelectorAll('.task-card'), function (t) { return parseInt(t.dataset.tarea, 10); });
  }

  function guardar(tarjeta, estado, conOrden) {
    var columna = tablero.querySelector('.kanban-column[data-estado="' + estado + '"]');
    var cuerpo = {estado: estado};
    if (conOrden) cuerpo.orden = ordenDe(columna);
    var url = tablero.dataset.moveUrl.replace('/0/mover/', '/' + tarjeta.dataset.tarea + '/mover/');
    return fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRFToken': token()},
      body: JSON.stringify(cuerpo)
    }).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }

  function moverConSelector(tarjeta, estado) {
    var selector = tarjeta.querySelector('.task-status-select');
    var previo = tarjeta.closest('.kanban-column').dataset.estado;
    var destino = tablero.querySelector('.kanban-column[data-estado="' + estado + '"] .kanban-drop');
    if (!destino || estado === previo) return;
    if (selector) selector.disabled = true;
    guardar(tarjeta, estado, false)
      .then(function () {
        destino.insertBefore(tarjeta, destino.querySelector('.kanban-empty'));
        if (selector) { selector.value = estado; selector.dataset.original = estado; }
        actualizarColumnas();
      })
      .catch(function () { if (selector) selector.value = previo; window.alert('No se pudo mover la tarea. Inténtalo de nuevo.'); })
      .finally(function () { if (selector) selector.disabled = false; });
  }

  /* --- Arrastrar y soltar con posición --- */
  function tarjetaDespues(zona, y) {
    var candidatas = Array.prototype.filter.call(zona.querySelectorAll('.task-card:not(.dragging)'), function (t) { return !t.hidden; });
    var mejor = {distancia: Number.NEGATIVE_INFINITY, elemento: null};
    candidatas.forEach(function (t) {
      var caja = t.getBoundingClientRect();
      var distancia = y - caja.top - caja.height / 2;
      if (distancia < 0 && distancia > mejor.distancia) mejor = {distancia: distancia, elemento: t};
    });
    return mejor.elemento;
  }

  if (editable) {
    var origen = null, siguienteOriginal = null, soltada = false;
    tablero.querySelectorAll('.task-card[draggable="true"]').forEach(function (tarjeta) {
      tarjeta.addEventListener('dragstart', function (e) {
        arrastrada = tarjeta; origen = tarjeta.parentNode; siguienteOriginal = tarjeta.nextSibling; soltada = false;
        tarjeta.classList.add('dragging');
        if (e.dataTransfer) { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', tarjeta.dataset.tarea); }
      });
      tarjeta.addEventListener('dragend', function () {
        tarjeta.classList.remove('dragging');
        // Si se soltó fuera del tablero, la tarjeta vuelve a donde estaba.
        if (!soltada && origen) { origen.insertBefore(tarjeta, siguienteOriginal); actualizarColumnas(); }
        tablero.querySelectorAll('.kanban-drop.over').forEach(function (z) { z.classList.remove('over'); });
        arrastrada = null;
      });
      var selector = tarjeta.querySelector('.task-status-select');
      if (selector) selector.addEventListener('change', function (e) { moverConSelector(tarjeta, e.target.value); });
    });
    tablero.querySelectorAll('.kanban-drop').forEach(function (zona) {
      zona.addEventListener('dragover', function (e) {
        if (!arrastrada) return;
        e.preventDefault();
        zona.classList.add('over');
        var despues = tarjetaDespues(zona, e.clientY);
        zona.insertBefore(arrastrada, despues || zona.querySelector('.kanban-empty'));
      });
      zona.addEventListener('dragleave', function (e) { if (!zona.contains(e.relatedTarget)) zona.classList.remove('over'); });
      zona.addEventListener('drop', function (e) {
        e.preventDefault();
        zona.classList.remove('over');
        if (!arrastrada) return;
        soltada = true;
        var tarjeta = arrastrada;
        var estado = zona.closest('.kanban-column').dataset.estado;
        var origenGuardado = origen, siguienteGuardado = siguienteOriginal;
        actualizarColumnas();
        guardar(tarjeta, estado, true)
          .then(function () {
            var selector = tarjeta.querySelector('.task-status-select');
            if (selector) { selector.value = estado; selector.dataset.original = estado; }
          })
          .catch(function () {
            origenGuardado.insertBefore(tarjeta, siguienteGuardado);  // vuelve a su lugar
            actualizarColumnas();
            window.alert('No se pudo mover la tarea. Inténtalo de nuevo.');
          });
      });
    });
  }

  /* --- Filtros --- */
  var panel = document.getElementById('filtrosTablero');
  if (panel) {
    var campos = panel.querySelectorAll('[data-filtro]');
    var resultado = document.getElementById('resultadoFiltro');
    var parametros = new URLSearchParams(window.location.search);
    campos.forEach(function (campo) {
      var valor = parametros.get(campo.dataset.filtro);
      if (valor === null) return;
      if (campo.type === 'checkbox') campo.checked = valor === '1'; else campo.value = valor;
    });

    function valorDe(nombre) {
      var campo = panel.querySelector('[data-filtro="' + nombre + '"]');
      if (!campo) return '';
      return campo.type === 'checkbox' ? (campo.checked ? '1' : '') : campo.value.trim();
    }

    function aplicar() {
      var q = valorDe('q').toLowerCase(), responsable = valorDe('responsable'), prioridad = valorDe('prioridad');
      var tipo = valorDe('tipo'), etiqueta = valorDe('etiqueta'), vencidas = valorDe('vencidas'), bloqueadas = valorDe('bloqueadas');
      var visibles = 0, total = 0;
      tablero.querySelectorAll('.task-card').forEach(function (t) {
        total++;
        var r = t.dataset.responsable;
        var ok = (!q || t.dataset.texto.indexOf(q) !== -1)
          && (!responsable || (responsable === 'yo' ? r === yo : responsable === 'nadie' ? r === '' : r === responsable))
          && (!prioridad || t.dataset.prioridad === prioridad)
          && (!tipo || t.dataset.tipo === tipo)
          && (!etiqueta || (' ' + t.dataset.etiquetas).indexOf(' ' + etiqueta + ' ') !== -1)
          && (!vencidas || t.dataset.vencida === '1')
          && (!bloqueadas || t.dataset.bloqueada === '1');
        t.hidden = !ok;
        if (ok) visibles++;
      });
      var activos = new URLSearchParams();
      campos.forEach(function (c) { var v = valorDe(c.dataset.filtro); if (v) activos.set(c.dataset.filtro, v); });
      var consulta = activos.toString();
      if (resultado) resultado.textContent = consulta ? visibles + ' de ' + total + ' tareas' : '';
      window.history.replaceState(null, '', window.location.pathname + (consulta ? '?' + consulta : ''));
    }

    campos.forEach(function (campo) { campo.addEventListener(campo.type === 'search' ? 'input' : 'change', aplicar); });
    var limpiar = document.getElementById('limpiarFiltros');
    if (limpiar) limpiar.addEventListener('click', function () {
      campos.forEach(function (c) { if (c.type === 'checkbox') c.checked = false; else c.value = ''; });
      aplicar();
    });
    aplicar();
  }

  actualizarColumnas();
})();
