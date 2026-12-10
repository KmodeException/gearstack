"""Shared settings for the GearStack project.

Every deployment-sensitive value is read from the environment so the same code
runs in development, CI and production. A `.env` file is read for local
convenience; real deployments should inject real environment variables
instead (12-factor).
"""

import logging
import os
from pathlib import Path

from django.utils.csp import CSP
from environ import Env

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = Env()

_ENV_FILE = BASE_DIR / ".env"
if _ENV_FILE.exists():
    Env.read_env(str(_ENV_FILE))

# --------------------------------------------------------------------------
# Core
# --------------------------------------------------------------------------
# Valor por defecto SOLO para desarrollo: es publico, asi que en
# produccion la app se niega a arrancar con el (ver production.py).
INSECURE_DEFAULT_SECRET_KEY = "django-insecure-dev-only-key-change-me"
SECRET_KEY = env("DJANGO_SECRET_KEY", default=INSECURE_DEFAULT_SECRET_KEY)
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

ROOT_URLCONF = "gearstack_core.urls"
WSGI_APPLICATION = "gearstack_core.wsgi.application"
ASGI_APPLICATION = "gearstack_core.asgi.application"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --------------------------------------------------------------------------
# Applications
# --------------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "django_htmx",
]

LOCAL_APPS = [
    "accounts",
    "inventory",
    "billing",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
]

# --------------------------------------------------------------------------
# Templates
# --------------------------------------------------------------------------
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.template.context_processors.csp",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "gearstack_core.context_processors.workspace",
            ],
        },
    },
]

# --------------------------------------------------------------------------
# Content-Security-Policy
# --------------------------------------------------------------------------
# La app no carga nada de terceros: todo el CSS y el JS son propios. La
# politica bloquea scripts que no vengan del propio dominio (el script inline
# de base.html va con nonce), prohibe iframes y objetos, y limita a donde
# se pueden enviar los formularios.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.NONCE],
    # El color de cada categoria se aplica con un atributo style en linea.
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    "img-src": [CSP.SELF, "data:"],
    "font-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "object-src": [CSP.NONE],
}

# --------------------------------------------------------------------------
# Limites de peticiones
# --------------------------------------------------------------------------
# Con la app detras de nginx, REMOTE_ADDR es la IP del proxy: para poder
# limitar por IP real hay que confiar en X-Forwarded-For. Solo activalo si la
# app NO es alcanzable directamente (topologia recomendada: nginx -> app en
# loopback).
TRUST_PROXY_HEADERS = env.bool("TRUST_PROXY_HEADERS", default=False)

# Fallos de login permitidos por combinacion (IP, email) antes de bloquear.
LOGIN_FAILURE_LIMIT = env.int("LOGIN_FAILURE_LIMIT", default=5)
# Fallos de login permitidos por IP (frena el spray contra muchas cuentas).
LOGIN_IP_FAILURE_LIMIT = env.int("LOGIN_IP_FAILURE_LIMIT", default=30)
# Fallos de login permitidos por email, sin mirar la IP. Cierra el hueco de
# rotar IPs (o de falsificar X-Forwarded-For) contra una misma cuenta. Es un
# limite alto a proposito: 20 intentos reales bloquean la cuenta 15 minutos,
# lo que es un bloqueo temporal aceptable y evita el bloqueo indefinido.
LOGIN_EMAIL_FAILURE_LIMIT = env.int("LOGIN_EMAIL_FAILURE_LIMIT", default=20)
# Ventana de bloqueo, en segundos.
LOGIN_LOCKOUT_SECONDS = env.int("LOGIN_LOCKOUT_SECONDS", default=900)
# Peticiones de reset de contrasena permitidas por IP y por email en una
# ventana de una hora. Sin esto, el formulario sirve para inundar de
# correos a una victima y para medir que cuentas existen.
PASSWORD_RESET_IP_LIMIT = env.int("PASSWORD_RESET_IP_LIMIT", default=20)
PASSWORD_RESET_EMAIL_LIMIT = env.int("PASSWORD_RESET_EMAIL_LIMIT", default=5)
PASSWORD_RESET_RATE_WINDOW = env.int("PASSWORD_RESET_RATE_WINDOW", default=3600)
# Altas de cuenta por IP y por email en una ventana de una hora. Cada alta
# crea un workspace y manda un correo: sin este tope, el alta abierta
# sirve para crear miles de cuentas y para usar el SMTP propio como
# relay de spam.
SIGNUP_IP_LIMIT = env.int("SIGNUP_IP_LIMIT", default=10)
SIGNUP_EMAIL_LIMIT = env.int("SIGNUP_EMAIL_LIMIT", default=3)
SIGNUP_RATE_WINDOW = env.int("SIGNUP_RATE_WINDOW", default=3600)
# Notificaciones de webhook aceptadas por IP en una ventana de 60 s.
WEBHOOK_RATE_LIMIT = env.int("WEBHOOK_RATE_LIMIT", default=60)
WEBHOOK_RATE_WINDOW = env.int("WEBHOOK_RATE_WINDOW", default=60)
# Ventana de tolerancia de la marca de tiempo de una notificacion de pago
# (segundos). Fuera de esta ventana la notificacion se considera reenviada.
WEBHOOK_TIMESTAMP_TOLERANCE = env.int("WEBHOOK_TIMESTAMP_TOLERANCE", default=300)

# --------------------------------------------------------------------------
# Authentication
# --------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "inventory:dashboard"
LOGOUT_REDIRECT_URL = "landing"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
# DATABASE_URL understands both sqlite:///... (development) and
# postgres://user:pass@host:5432/db (production).
DATABASES = {"default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")}

# --------------------------------------------------------------------------
# Internationalisation
# --------------------------------------------------------------------------
LANGUAGE_CODE = "es-cl"
TIME_ZONE = "America/Santiago"
USE_I18N = True
USE_TZ = True

# --------------------------------------------------------------------------
# Static & media
# --------------------------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# --------------------------------------------------------------------------
# Business rules
# --------------------------------------------------------------------------
# Maximum number of items allowed on the free plan (paywall limit).
FREE_PLAN_ITEM_LIMIT = env.int("FREE_PLAN_ITEM_LIMIT", default=30)

# Billing provider: "mercadopago", "flow", "stripe" or "lemonsqueezy".
# Lemon Squeezy closed new sign-ups on 2026-11-16 and stops processing
# payments on 2027-03-31, so it is only kept for merchants that already had a
# store. Stripe and Stripe Managed Payments are not available to businesses
# registered in Chile.
BILLING_PROVIDER = env("BILLING_PROVIDER", default="mercadopago")
# Shared secret used to sign/verify webhook payloads.
BILLING_WEBHOOK_SECRET = env("BILLING_WEBHOOK_SECRET", default="")
# Where the user is sent to pay. Replace with the real checkout URL.
BILLING_CHECKOUT_URL = env("BILLING_CHECKOUT_URL", default="")
# Credentials per provider.
BILLING_MP_ACCESS_TOKEN = env("BILLING_MP_ACCESS_TOKEN", default="")
BILLING_FLOW_API_KEY = env("BILLING_FLOW_API_KEY", default="")
BILLING_FLOW_SECRET_KEY = env("BILLING_FLOW_SECRET_KEY", default="")
BILLING_FLOW_API_URL = env("BILLING_FLOW_API_URL", default="https://api.flow.cl/api")
# Development escape hatch to flip a workspace to Pro without a real payment.
# Always False in production.
ALLOW_MANUAL_PRO_ACTIVATION = env.bool("ALLOW_MANUAL_PRO_ACTIVATION", default=False)
# NOTE: read with os.environ on purpose. django-environ treats a leading "$"
# as a variable-proxy prefix, so a price like "$9.990 CLP/mes" makes it
# recurse infinitely. Env.read_env() already populates os.environ, so this
# still honours values coming from the .env file.
BILLING_PRO_PRICE_LABEL = os.environ.get(
    "BILLING_PRO_PRICE_LABEL", "$9.990 CLP/mes"
)
# Precio del plan Pro en la moneda de la pasarela (CLP, sin decimales).
# Es el monto que se manda a Flow o a Mercado Pago al abrir el checkout.
BILLING_PRO_PRICE_AMOUNT = env.int("BILLING_PRO_PRICE_AMOUNT", default=9990)
# Moneda del checkout.
BILLING_CURRENCY = env("BILLING_CURRENCY", default="CLP")
# A donde vuelve el usuario despues de pagar. Vacio = la pantalla de upgrade.
BILLING_SUCCESS_URL = env("BILLING_SUCCESS_URL", default="")
# Limite de apertura de checkouts por espacio de trabajo: cada apertura
# llama a la pasarela, asi que sin tope un usuario puede llenarla de pedidos.
CHECKOUT_RATE_LIMIT = env.int("CHECKOUT_RATE_LIMIT", default=5)
CHECKOUT_RATE_WINDOW = env.int("CHECKOUT_RATE_WINDOW", default=3600)
# Dias que vale el plan cuando el proveedor no informa el fin del periodo.
BILLING_PRO_PERIOD_DAYS = env.int("BILLING_PRO_PERIOD_DAYS", default=30)
# Base del sitio para las urls absolutas (webhook y retorno del pago).
# Con ALLOWED_HOSTS='*' la cabecera Host la manda el cliente: sin esto la
# url de notificacion podria ir a un host ajeno.
SITE_URL = env("SITE_URL", default="")

# Enlace al codigo fuente. La AGPL (seccion 13) pide que quien use la
# aplicacion via red pueda obtener el codigo fuente; como el repo es publico
# y esta enlazado desde el pie, se cumple de forma visible.
SOURCE_URL = os.environ.get(
    "SOURCE_URL", "https://github.com/KmodeException/gearstack"
)

# --------------------------------------------------------------------------
# Email
# --------------------------------------------------------------------------
EMAIL_BACKEND = env(
    "EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend"
)
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="no-reply@gearstack.app")
# Correos que salen desde la app (los errores del servidor aparte).
SERVER_EMAIL = DEFAULT_FROM_EMAIL
# Segundos que se espera al SMTP antes de rendirse: un SMTP colgado no
# puede dejar la peticion esperando para siempre.
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=10)

# --------------------------------------------------------------------------
# Cache
# --------------------------------------------------------------------------
# La cache guarda los contadores de los limites de peticiones (intentos de
# login y notificaciones del webhook). Con la cache local de Django
# (LocMemCache) cada worker de gunicorn lleva su propio contador, asi que el
# limite real se multiplica por el numero de workers. Con Redis hay un solo
# contador y el limite se respeta de verdad.
REDIS_URL = env("REDIS_URL", default="")


def build_caches(redis_url: str) -> dict:
    """Configuracion de cache segun haya Redis compartido o no."""
    if redis_url:
        return {
            "default": {
                "BACKEND": "django.core.cache.backends.redis.RedisCache",
                "LOCATION": redis_url,
                "OPTIONS": {
                    # Si Redis esta caido la peticion no se queda esperando:
                    # los contadores degradan a "sin limite" en vez de tumbar
                    # el inicio de sesion de toda la app.
                    "socket_connect_timeout": 2,
                    "socket_timeout": 2,
                },
            }
        }
    return {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "gearstack-local",
        }
    }


CACHES = build_caches(REDIS_URL)

if not REDIS_URL and not DEBUG:
    logging.getLogger(__name__).warning(
        "REDIS_URL no esta definido: los contadores de rate limit quedan "
        "por proceso (LocMemCache) y el limite real se multiplica por el "
        "numero de workers de gunicorn."
    )


# --------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{asctime}] {levelname} {name} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
    },
}
