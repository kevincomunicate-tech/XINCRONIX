"""Contadores de la campana y del menú: notificaciones y mensajes sin leer.

Son perezosos: la consulta solo corre si la plantilla los usa, y una sola vez.
"""

from django.utils.functional import SimpleLazyObject

from .models import Mensaje


class Contador:
    """Número calculado al primer uso. Sirve en {% if %}, {{ }} y en el filtro |add."""

    def __init__(self, calcular):
        self._calcular = calcular
        self._valor = None

    def __int__(self):
        if self._valor is None:
            self._valor = int(self._calcular())
        return self._valor

    __index__ = __int__

    def __bool__(self):
        return int(self) > 0

    def __str__(self):
        return str(int(self))

    def __eq__(self, otro):
        return int(self) == otro

    def __hash__(self):
        return hash(int(self))


def avisos(request):
    usuario = getattr(request, "user", None)
    if not usuario or not usuario.is_authenticated:
        return {}
    return {
        "notificaciones_recientes": SimpleLazyObject(lambda: list(usuario.notificaciones.all()[:8])),
        "notificaciones_sin_leer": Contador(lambda: usuario.notificaciones.filter(leida=False).count()),
        "mensajes_sin_leer": Contador(lambda: Mensaje.objects.filter(destinatario=usuario, leido=False).count()),
    }
