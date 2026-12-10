"""Tests del reset de contrasena y del envio de correo de GearStack."""

import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Workspace
from gearstack_core.mail import send_gearstack_mail

User = get_user_model()

CLAVE = "ClaveSegura123"
CLAVE_NUEVA = "ClaveNuevaSegura123"

# El hasher de produccion (PBKDF2) cuesta casi un segundo por usuario y la
# suite se va a mas de un minuto. Aqui no se prueba el hashing, asi que se usa
# el hasher rapido que Django recomienda para tests.
HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class MailHelperTests(TestCase):
    """La capa de correo: nunca tumba la peticion."""

    def test_un_correo_valido_devuelve_true(self):
        enviado = send_gearstack_mail(
            subject="Prueba",
            to="destino@example.com",
            body="contenido",
        )
        self.assertTrue(enviado)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Prueba")

    @override_settings(EMAIL_BACKEND="no_existe.NoBackend")
    def test_un_correo_fallido_devuelve_false_y_no_tumba(self):
        enviado = send_gearstack_mail(
            subject="Prueba",
            to="destino@example.com",
            body="contenido",
        )
        self.assertFalse(enviado)

    def test_el_asunto_no_puede_inyectar_cabeceras(self):
        """Un salto de linea en el asunto seria inyeccion de cabeceras."""
        send_gearstack_mail(
            subject="Hola\nBcc: otro@example.com",
            to="destino@example.com",
            body="contenido",
        )
        self.assertNotIn("\n", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].subject, "Hola Bcc: otro@example.com")

    def test_correo_sin_destinatario_no_hace_nada(self):
        self.assertFalse(send_gearstack_mail(subject="Prueba", to="", body="x"))
        self.assertEqual(len(mail.outbox), 0)


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class PasswordResetFlowTests(TestCase):
    """El camino completo: pedir, recibir el correo, cambiar la clave, entrar."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="reset@example.com", password=CLAVE
        )
        Workspace.objects.create(owner=self.user, name="Mi Espacio")

    def _pedir_reset(self, email="reset@example.com"):
        return self.client.post(reverse("accounts:password_reset"), {"email": email})

    def _token_del_correo(self, indice=0):
        """Saca el uidb64 y el token de la url que va en el correo."""
        cuerpo = mail.outbox[indice].body
        match = re.search(r"/accounts/reset/confirm/([^/\s]+)/([^/\s]+)", cuerpo)
        self.assertIsNotNone(match, "el correo no trae el enlace de reset")
        return match.group(1), match.group(2)

    def test_la_pantalla_de_reset_es_publica(self):
        """Sin esto, LoginRequiredMiddleware rebotaria el reset al login."""
        respuesta = self.client.get(reverse("accounts:password_reset"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Restablecer contraseña")

    def test_el_login_ofrece_el_enlace_al_reset(self):
        respuesta = self.client.get(reverse("accounts:login"))
        self.assertContains(respuesta, reverse("accounts:password_reset"))

    def test_pedir_reset_manda_el_correo(self):
        respuesta = self._pedir_reset()
        self.assertRedirects(respuesta, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            mail.outbox[0].subject, "Restablece tu contraseña de GearStack"
        )
        self.assertIn("reset@example.com", mail.outbox[0].body)

    def test_el_correo_no_lleva_la_contrasena(self):
        """La contrasena viaja sola en el formulario, nunca en el correo."""
        self._pedir_reset()
        self.assertNotIn(CLAVE, mail.outbox[0].body)
        html = mail.outbox[0].alternatives[0][0]
        self.assertNotIn(CLAVE, html)

    def test_el_enlace_usa_site_url_cuando_esta_definido(self):
        with override_settings(SITE_URL="https://gearstack.cl"):
            self._pedir_reset()
        self.assertIn(
            "https://gearstack.cl/accounts/reset/confirm/", mail.outbox[0].body
        )

    def test_el_flujo_completo_cambia_la_contrasena_y_permite_entrar(self):
        self._pedir_reset()
        uid, token = self._token_del_correo()

        # El enlace con el token redirige a la pantalla sin token (para que
        # no se leaks por el Referer).
        url = reverse(
            "accounts:password_reset_confirm",
            kwargs={"uidb64": uid, "token": token},
        )
        respuesta = self.client.get(url)
        self.assertEqual(respuesta.status_code, 302)
        form_url = respuesta["Location"]
        self.assertTrue(form_url.endswith("/set-password/"))

        respuesta = self.client.get(form_url)
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.context["validlink"])

        respuesta = self.client.post(
            form_url,
            {"new_password1": CLAVE_NUEVA, "new_password2": CLAVE_NUEVA},
        )
        self.assertRedirects(respuesta, reverse("accounts:password_reset_complete"))

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(CLAVE_NUEVA))
        self.assertFalse(self.user.check_password(CLAVE))

        # Y con la clave nueva se puede entrar.
        respuesta = self.client.post(
            reverse("accounts:login"),
            {"username": "reset@example.com", "password": CLAVE_NUEVA},
        )
        self.assertRedirects(respuesta, reverse("inventory:dashboard"))

    def test_el_cambio_de_contrasena_manda_aviso(self):
        self._pedir_reset()
        uid, token = self._token_del_correo()
        respuesta = self.client.get(
            reverse(
                "accounts:password_reset_confirm",
                kwargs={"uidb64": uid, "token": token},
            )
        )
        self.client.post(
            respuesta["Location"],
            {"new_password1": CLAVE_NUEVA, "new_password2": CLAVE_NUEVA},
        )
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(
            mail.outbox[1].subject, "Tu contraseña de GearStack cambió"
        )

    def test_el_enlace_sirve_una_sola_vez(self):
        self._pedir_reset()
        uid, token = self._token_del_correo()
        url = reverse(
            "accounts:password_reset_confirm",
            kwargs={"uidb64": uid, "token": token},
        )
        respuesta = self.client.get(url)
        self.client.post(
            respuesta["Location"],
            {"new_password1": CLAVE_NUEVA, "new_password2": CLAVE_NUEVA},
        )
        # El mismo token ya no vale: la contrasena cambio.
        respuesta = self.client.get(url)
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(respuesta.context["validlink"])

    def test_un_token_invalido_muestra_el_aviso(self):
        url = reverse(
            "accounts:password_reset_confirm",
            kwargs={"uidb64": "MQ", "token": "token-inventado"},
        )
        respuesta = self.client.get(url)
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(respuesta.context["validlink"])

    def test_un_email_inexistente_no_revela_nada(self):
        """La respuesta es la misma exista o no la cuenta: no se escanean."""
        respuesta = self._pedir_reset(email="nadie@example.com")
        self.assertRedirects(respuesta, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_una_contrasena_corta_se_rechaza(self):
        self._pedir_reset()
        uid, token = self._token_del_correo()
        respuesta = self.client.get(
            reverse(
                "accounts:password_reset_confirm",
                kwargs={"uidb64": uid, "token": token},
            )
        )
        respuesta = self.client.post(
            respuesta["Location"],
            {"new_password1": "corta1", "new_password2": "corta1"},
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.context["form"].errors)

    @override_settings(PASSWORD_RESET_EMAIL_LIMIT=2, PASSWORD_RESET_IP_LIMIT=100)
    def test_el_reset_esta_limitado_por_email(self):
        for _ in range(2):
            self.assertEqual(self._pedir_reset().status_code, 302)
        respuesta = self._pedir_reset()
        self.assertEqual(respuesta.status_code, 429)
        self.assertContains(respuesta, "Demasiadas solicitudes", status_code=429)

    @override_settings(PASSWORD_RESET_IP_LIMIT=1, PASSWORD_RESET_EMAIL_LIMIT=100)
    def test_el_reset_esta_limitado_por_ip(self):
        self.assertEqual(self._pedir_reset().status_code, 302)
        respuesta = self._pedir_reset(email="otro@example.com")
        self.assertEqual(respuesta.status_code, 429)


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class WelcomeEmailTests(TestCase):
    """El alta de cuenta avisa por correo."""

    def setUp(self):
        cache.clear()

    def test_el_alta_manda_el_correo_de_bienvenida(self):
        self.client.post(
            reverse("accounts:signup"),
            {
                "email": "nuevo@example.com",
                "full_name": "Taller Norte",
                "password1": CLAVE,
                "password2": CLAVE,
            },
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Bienvenido a GearStack")
        self.assertIn("Taller Norte", mail.outbox[0].body)

    @override_settings(EMAIL_BACKEND="no_existe.NoBackend")
    def test_el_alta_no_se_cae_si_el_correo_falla(self):
        """Perder un correo es malo; perder el alta es peor."""
        respuesta = self.client.post(
            reverse("accounts:signup"),
            {
                "email": "nuevo@example.com",
                "password1": CLAVE,
                "password2": CLAVE,
            },
        )
        self.assertRedirects(respuesta, reverse("inventory:dashboard"))
        self.assertTrue(User.objects.filter(email="nuevo@example.com").exists())
