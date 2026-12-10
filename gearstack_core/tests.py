"""Tests de configuracion y de las cabeceras de seguridad."""

import importlib
import os
import re

from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from gearstack_core import throttling
from gearstack_core.settings.base import INSECURE_DEFAULT_SECRET_KEY, build_caches


class ContentSecurityPolicyTests(TestCase):
    """La politica de seguridad de contenido debe viajar en cada pagina."""

    def test_csp_header_is_present(self):
        response = self.client.get(reverse("landing"))
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self' 'nonce-", policy)
        self.assertIn("object-src 'none'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertIn("base-uri 'self'", policy)

    def test_inline_script_carries_the_nonce(self):
        response = self.client.get(reverse("landing"))
        policy = response.headers["Content-Security-Policy"]
        nonce = re.search(r"'nonce-([^']+)'", policy).group(1)
        self.assertContains(response, f'nonce="{nonce}"')

    def test_static_scripts_come_from_the_same_origin(self):
        response = self.client.get(reverse("landing"))
        policy = response.headers["Content-Security-Policy"]
        self.assertNotIn("unsafe-eval", policy)
        self.assertIn("connect-src 'self'", policy)


class SharedCacheTests(SimpleTestCase):
    """Los contadores de rate limit deben vivir en una cache compartida."""

    def test_redis_is_used_when_the_url_is_present(self):
        caches = build_caches("redis://cache:6379/0")
        self.assertEqual(
            caches["default"]["BACKEND"],
            "django.core.cache.backends.redis.RedisCache",
        )
        self.assertEqual(caches["default"]["LOCATION"], "redis://cache:6379/0")

    def test_local_cache_is_the_fallback(self):
        caches = build_caches("")
        self.assertEqual(
            caches["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )

    def test_a_cache_outage_does_not_block_or_crash(self):
        """Si Redis cae, los limites se desactivan: nadie se queda sin entrar."""
        with mock.patch("gearstack_core.throttling.cache") as fake:
            fake.add.side_effect = RuntimeError("redis caido")
            fake.get.side_effect = RuntimeError("redis caido")
            fake.incr.side_effect = RuntimeError("redis caido")
            fake.delete.side_effect = RuntimeError("redis caido")

            self.assertEqual(throttling.hit("clave"), 0)
            self.assertFalse(throttling.is_blocked("clave", 1))
            throttling.clear("clave")


class ProductionSettingsTests(SimpleTestCase):
    """En produccion la app no debe arrancar con una SECRET_KEY conocida."""

    BASE_ENV = {
        "DATABASE_URL": "sqlite:///:memory:",
        "ALLOWED_HOSTS": "ejemplo.cl",
        "REDIS_URL": "redis://cache:6379/0",
        # Sin SMTP no hay reset de contrasena ni aviso de alta de cuenta.
        "EMAIL_HOST": "smtp.ejemplo.cl",
    }
    # Entorno valido para restaurar el modulo al final de cada prueba.
    SAFE_ENV = {**BASE_ENV, "DJANGO_SECRET_KEY": "clave-de-referencia-para-los-tests"}

    def _reload_production(self, environ):
        """Recarga el modulo de produccion con un entorno controlado."""
        original = dict(os.environ)
        try:
            os.environ.clear()
            os.environ.update(environ)
            # El import va despues de fijar el entorno: si el modulo todavia
            # no estaba cargado, se ejecuta con estos valores.
            production = importlib.import_module("gearstack_core.settings.production")
            importlib.reload(production)
        finally:
            os.environ.clear()
            os.environ.update({**self.SAFE_ENV, **original})
            importlib.reload(
                importlib.import_module("gearstack_core.settings.production")
            )

    def test_missing_secret_key_is_refused(self):
        environ = {**self.BASE_ENV, "DJANGO_SECRET_KEY": ""}
        with self.assertRaises(ImproperlyConfigured) as contexto:
            self._reload_production(environ)
        self.assertIn("DJANGO_SECRET_KEY", str(contexto.exception))

    def test_insecure_default_secret_key_is_refused(self):
        environ = {**self.BASE_ENV, "DJANGO_SECRET_KEY": INSECURE_DEFAULT_SECRET_KEY}
        with self.assertRaises(ImproperlyConfigured) as contexto:
            self._reload_production(environ)
        self.assertIn("DJANGO_SECRET_KEY", str(contexto.exception))

    def test_unique_secret_key_starts_fine(self):
        environ = {**self.BASE_ENV, "DJANGO_SECRET_KEY": "clave-aleatoria-de-prueba-1234"}
        self._reload_production(environ)

    def test_redis_url_is_required(self):
        """Sin cache compartida los limites serian por proceso."""
        environ = {
            **self.BASE_ENV,
            "DJANGO_SECRET_KEY": "clave-aleatoria-de-prueba-1234",
        }
        environ.pop("REDIS_URL")
        with self.assertRaises(ImproperlyConfigured) as contexto:
            self._reload_production(environ)
        self.assertIn("REDIS_URL", str(contexto.exception))

    def test_email_host_is_required(self):
        """Sin SMTP el reset de contrasena no llega a nadie.

        Es mejor que la app no arranque a que arranque sin correo: el fallo
        se descubre tarde, el dia que un cliente pierde su clave.
        """
        environ = {
            **self.BASE_ENV,
            "DJANGO_SECRET_KEY": "clave-aleatoria-de-prueba-1234",
        }
        environ.pop("EMAIL_HOST")
        with self.assertRaises(ImproperlyConfigured) as contexto:
            self._reload_production(environ)
        self.assertIn("EMAIL_HOST", str(contexto.exception))

    def test_a_non_smtp_backend_does_not_require_a_host(self):
        """Un despliegue de prueba con el backend de consola debe arrancar."""
        environ = {
            **self.BASE_ENV,
            "DJANGO_SECRET_KEY": "clave-aleatoria-de-prueba-1234",
            "EMAIL_BACKEND": "django.core.mail.backends.console.EmailBackend",
        }
        environ.pop("EMAIL_HOST")
        self._reload_production(environ)
