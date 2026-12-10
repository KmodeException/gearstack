"""Limites de peticiones basados en la cache de Django.

Sirven para frenar la fuerza bruta contra el login y el abuso de endpoints
publicos (el webhook de pagos). La idea es simple: un contador en la cache
con una ventana de tiempo.

Regla de diseno: la clave siempre incluye la IP del cliente. Asi un atacante
no puede bloquear la cuenta de otra persona: al fallar el login solo se
bloquea la combinacion (IP, email) que esta fallando, y el titular sigue
entrando desde otra IP.
"""

from django.conf import settings
from django.core.cache import cache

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
    """Suma un golpe al contador y devuelve el total."""
    if cache.add(key, 1, window):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        # La entrada expiro entre el add y el incr: se reinicia.
        cache.set(key, 1, window)
        return 1


def is_blocked(key, limit):
    """True si la clave ya alcanzo el limite de fallos permitidos.

    No modifica el contador. Con limit=5 se permiten 5 fallos: el sexto
    intento ya encuentra la combinacion bloqueada.
    """
    if limit <= 0:
        return False
    return cache.get(key, 0) >= limit


def clear(key):
    """Borra el contador (por ejemplo, tras un login exitoso)."""
    cache.delete(key)
