"""Shared settings for the GearStack project.

Every deployment-sensitive value is read from the environment so the same code
runs in development, CI and production. A `.env` file is read for local
convenience; real deployments should inject real environment variables
instead (12-factor).
"""

import os
from pathlib import Path

from environ import Env

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = Env()

_ENV_FILE = BASE_DIR / ".env"
if _ENV_FILE.exists():
    Env.read_env(str(_ENV_FILE))

# --------------------------------------------------------------------------
# Core
# --------------------------------------------------------------------------
SECRET_KEY = env("DJANGO_SECRET_KEY", default="django-insecure-dev-only-key-change-me")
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
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "gearstack_core.context_processors.workspace",
            ],
        },
    },
]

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
