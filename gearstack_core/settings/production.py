"""Production settings.

Assumes the process runs behind a TLS-terminating reverse proxy (nginx) and is
started by gunicorn. Every value that differs from development is explicit.
"""

import logging
import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403
from .base import BASE_DIR, INSECURE_DEFAULT_SECRET_KEY, env  # noqa: F401

DEBUG = False

# La activacion manual de Pro es una puerta trasera: sin el, cualquier
# usuario logueado que haga un POST puede quedarse con Pro sin pagar. En
# produccion la unica via es el pago confirmado por el webhook, asi que
# el flag se fuerza a False aunque el entorno lo tenga en True.
#
# La excepcion es un despliegue de demostracion, que lo tiene que pedir
# explicitamente con DEMO_MODE=True: son dos interruptores, no uno, para que
# un .env de pruebas no se convierta en Pro gratis en produccion.
DEMO_MODE = env.bool("DEMO_MODE", default=False)
ALLOW_MANUAL_PRO_ACTIVATION = (
    env.bool("ALLOW_MANUAL_PRO_ACTIVATION", default=True) if DEMO_MODE else False
)

# A production deployment must always define its database explicitly.
if not os.environ.get("DATABASE_URL"):
    raise ImproperlyConfigured("DATABASE_URL must be set in production.")

# Un ALLOWED_HOSTS ausente hace que Django responda 400 a TODO, con un
# error que aparece en el log del contenedor y no en la consola de despliegue.
# Mejor fallar al arrancar, con un mensaje claro.
if not os.environ.get("ALLOWED_HOSTS"):
    raise ImproperlyConfigured("ALLOWED_HOSTS must be set in production.")

# La cache compartida es lo que hace que los contadores de rate limit sean
# globales: con la cache local de Django cada worker de gunicorn lleva el
# suyo y el limite se multiplica por el numero de workers.
if not os.environ.get("REDIS_URL"):
    raise ImproperlyConfigured(
        "REDIS_URL must be set in production: the shared cache is what makes "
        "the rate limit counters global across gunicorn workers."
    )

# La SECRET_KEY por defecto de desarrollo es PUBLICA: con ella se pueden
# falsificar sesiones y tokens CSRF. En produccion es obligatoria y tiene que
# ser distinta de ese valor por defecto.
_secret_key = os.environ.get("DJANGO_SECRET_KEY", "")
if not _secret_key or _secret_key == INSECURE_DEFAULT_SECRET_KEY:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be set to a unique random value in production. "
        "Generate one with: python3 -c \"import secrets; print(secrets.token_urlsafe(64))\""
    )

DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

# --------------------------------------------------------------------------
# Security
# --------------------------------------------------------------------------
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

SESSION_COOKIE_SECURE = env.bool("SESSION_COOKIE_SECURE", default=True)
CSRF_COOKIE_SECURE = env.bool("CSRF_COOKIE_SECURE", default=True)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

SESSION_COOKIE_AGE = env.int("SESSION_COOKIE_AGE", default=3600)

# La app corre detras de nginx y solo se publica en loopback: se puede
# confiar en X-Forwarded-For para saber la IP real del cliente (la que usa
# el limite de intentos de login). Si expones la app directamente, dejalo en
# False.
TRUST_PROXY_HEADERS = env.bool("TRUST_PROXY_HEADERS", default=True)
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

# --------------------------------------------------------------------------
# Static files served by WhiteNoise
# --------------------------------------------------------------------------
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# --------------------------------------------------------------------------
# Email
# --------------------------------------------------------------------------
EMAIL_BACKEND = env(
    "EMAIL_BACKEND", default="django.core.mail.backends.smtp.EmailBackend"
)
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="no-reply@gearstack.app")
SERVER_EMAIL = DEFAULT_FROM_EMAIL
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=10)

# Sin SMTP configurado el reset de contrasena no llega a nadie y el alta de
# cuenta no avisa nada. Es mejor fallar al arrancar que descubrirlo el dia
# que un cliente pierde su clave y no puede recuperarla.
_es_smtp = EMAIL_BACKEND.endswith("smtp.EmailBackend")
if _es_smtp and not EMAIL_HOST:
    raise ImproperlyConfigured(
        "EMAIL_HOST must be set in production when EMAIL_BACKEND is the SMTP "
        "backend: without it no email is delivered, so the password reset "
        "would silently do nothing."
    )
if not _es_smtp:
    logging.getLogger(__name__).warning(
        "EMAIL_BACKEND no es SMTP (%s): los correos salen por consola y no "
        "llegan a los usuarios.",
        EMAIL_BACKEND,
    )
if _es_smtp and not EMAIL_HOST_USER:
    logging.getLogger(__name__).warning(
        "EMAIL_HOST_USER esta vacio: el SMTP no pide autenticacion. Si el "
        "servidor la exige, el envio de correo fallara."
    )

LOGGING["loggers"]["django"]["level"] = env("DJANGO_LOG_LEVEL", default="INFO")
