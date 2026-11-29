"""Salas de videollamada.

Por defecto usa Jitsi Meet (https://meet.jit.si): no necesita cuenta ni clave y
funciona en el navegador y en el móvil. Para usar un servidor Jitsi propio se
cambia VIDEOLLAMADAS_URL_BASE en el archivo .env.

El nombre de la sala lleva una parte aleatoria (secrets): no se puede adivinar
para colarse en la llamada de otro equipo.
"""

import re
import secrets
import unicodedata

from django.conf import settings


def _slug(texto):
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    texto = re.sub(r"[^A-Za-z0-9]+", "-", texto).strip("-")
    return texto[:40] or "Equipo"


def nueva_sala(nombre):
    base = getattr(settings, "VIDEOLLAMADAS_URL_BASE", "https://meet.jit.si").rstrip("/")
    return f"{base}/Xincronix-{_slug(nombre)}-{secrets.token_hex(6)}"
