"""Tests de configuracion y de las cabeceras de seguridad."""

import importlib
import os
import re

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from gearstack_core.settings.base import INSECURE_DEFAULT_SECRET_KEY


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


class ProductionSettingsTests(SimpleTestCase):
    """En produccion la app no debe arrancar con una SECRET_KEY conocida."""

    BASE_ENV = {
        "DATABASE_URL": "sqlite:///:memory:",
        "ALLOWED_HOSTS": "ejemplo.cl",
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
