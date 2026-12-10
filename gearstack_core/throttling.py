"""Limites de peticiones basados en la cache.

La cache es la que hace que los contadores se compartan entre los workers
de gunicorn: con la cache local de Django cada worker lleva el suyo y el
limite se multiplica. En produccion se usa Redis (ver CACHES en settings).

Regla de diseno: la clave siempre incluye la IP del cliente. Asi un atacante
no puede bloquear la cuenta de otra persona: al fallar el login solo se
bloquea la combinacion (IP, email) que esta fallando, y el titular sigue
entrando desde otra IP. El contador por email, con un limite mas alto,
cierra el hueco de rotar IPs.

Regla de robustez: si la cache no esta disponible, los contadores degradan a
"sin limite" en vez de tirar la peticion. Una caida de Redis no debe dejar
sin entrar a nadie a la aplicacion.
"""

import logging

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

# Ventana por defecto de los contadores, en segundos.
DEFAULT_WINDOW = 900


def client_ip(request):
    """IP real del cliente.

    Detras de un proxy inverso la app ve la IP del proxy, asi que se usa el
    ultimo valor de X-Forwarded-For: es el que agrega el proxy (nginx usa
    $proxy_add_x_forwarded_for), no el que puede mandar el cliente. Solo se
    usa si el operador declara que hay un proxy de confianza
    (TRUST_PROXY_HEADERS); con la app expuesta directamente manda REMOTE_ADDR.
    """
    if getattr(settings, "TRUST_PROXY_HEADERS", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR", "") or "desconocida"


def make_key(prefix, *parts):
    """Construye una clave de cache a partir de un prefijo y sus partes."""
    return ":".join([prefix] + [str(part) for part in parts])


def hit(key, window=DEFAULT_WINDOW):
    """Suma un golpe al contador y devuelve el total.

    Devuelve 0 si la cache no responde: el limite queda inactivo en vez de
    romper la peticion.
    """
    try:
        if cache.add(key, 1, window):
            return 1
        try:
            return cache.incr(key)
        except ValueError:
            # La entrada expiro entre el add y el incr: se reinicia.
            cache.set(key, 1, window)
            return 1
    except Exception:  # noqa: BLE001 - la cache no debe tumbar la app
        logger.warning("Cache no disponible al contar %s: sin limite.", key)
        return 0


def is_blocked(key, limit):
    """True si la clave ya alcanzo el limite de fallos permitidos.

    No modifica el contador. Con limit=5 se permiten 5 fallos: el sexto
    intento ya encuentra la combinacion bloqueada.
    """
    if limit <= 0:
        return False
    try:
        return cache.get(key, 0) >= limit
    except Exception:  # noqa: BLE001 - si no se puede leer, no se bloquea
        logger.warning("Cache no disponible al leer %s: sin limite.", key)
        return False


def clear(key):
    """Borra el contador (por ejemplo, tras un login exitoso)."""
    try:
        cache.delete(key)
    except Exception:  # noqa: BLE001
        logger.warning("Cache no disponible al limpiar %s.", key)
