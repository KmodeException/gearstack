"""Tests for registration, login and workspace creation."""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Workspace

User = get_user_model()

# El hasher de produccion (PBKDF2) cuesta casi un segundo por usuario y la
# suite se va a minutos. Aqui no se prueba el hashing, asi que se usa el
# hasher rapido que Django recomienda para tests.
HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class SignUpTests(TestCase):
    def test_signup_creates_user_and_workspace(self):
        response = self.client.post(
            reverse("accounts:signup"),
            {
                "email": "nuevo@example.com",
                "full_name": "Taller Norte",
                "workspace_name": "Taller Norte",
                "password1": "ClaveSegura123",
                "password2": "ClaveSegura123",
            },
        )
        self.assertRedirects(response, reverse("inventory:dashboard"))
        user = User.objects.get(email="nuevo@example.com")
        self.assertTrue(user.check_password("ClaveSegura123"))
        self.assertEqual(user.workspaces.count(), 1)
        self.assertEqual(user.workspaces.first().name, "Taller Norte")

    def test_signup_creates_default_workspace_name(self):
        self.client.post(
            reverse("accounts:signup"),
            {
                "email": "sinws@example.com",
                "password1": "ClaveSegura123",
                "password2": "ClaveSegura123",
            },
        )
        user = User.objects.get(email="sinws@example.com")
        self.assertEqual(user.workspaces.count(), 1)
        self.assertTrue(user.workspaces.first().name)

    def test_duplicate_email_is_rejected(self):
        User.objects.create_user(email="dup@example.com", password="ClaveSegura123")
        response = self.client.post(
            reverse("accounts:signup"),
            {
                "email": "dup@example.com",
                "password1": "ClaveSegura123",
                "password2": "ClaveSegura123",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"], "email", "Ya existe una cuenta con ese email."
        )

    def test_password_mismatch_is_rejected(self):
        response = self.client.post(
            reverse("accounts:signup"),
            {
                "email": "mismatch@example.com",
                "password1": "ClaveSegura123",
                "password2": "OtraClave123",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email="mismatch@example.com").exists())


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class LoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="login@example.com", password="ClaveSegura123"
        )
        Workspace.objects.create(owner=self.user, name="Mi Espacio")

    def test_login_with_email(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "login@example.com", "password": "ClaveSegura123"},
        )
        self.assertRedirects(response, reverse("inventory:dashboard"))
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    def test_login_with_wrong_password(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "login@example.com", "password": "ClaveIncorrecta"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_logout(self):
        self.client.login(username="login@example.com", password="ClaveSegura123")
        response = self.client.post(reverse("accounts:logout"))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(response.wsgi_request.user.is_authenticated)


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class AccessControlTests(TestCase):
    def test_dashboard_requires_login(self):
        response = self.client.get(reverse("inventory:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class LoginThrottleTests(TestCase):
    """La fuerza bruta contra el login se corta por combinacion (IP, email)."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="throttle@example.com", password="ClaveSegura123"
        )

    def _post(self, password, email="throttle@example.com"):
        return self.client.post(
            reverse("accounts:login"), {"username": email, "password": password}
        )

    def test_repeated_failures_are_blocked(self):
        for _ in range(5):
            self.assertEqual(self._post("ClaveIncorrecta").status_code, 200)
        respuesta = self._post("ClaveIncorrecta")
        self.assertEqual(respuesta.status_code, 429)
        self.assertContains(
            respuesta, "Demasiados intentos fallidos", status_code=429
        )

    def test_correct_password_is_also_refused_while_locked(self):
        for _ in range(5):
            self._post("ClaveIncorrecta")
        self.assertEqual(self._post("ClaveSegura123").status_code, 429)

    def test_a_successful_login_clears_the_counter(self):
        self._post("ClaveIncorrecta")
        self.assertEqual(self._post("ClaveSegura123").status_code, 302)
        for _ in range(4):
            self._post("ClaveIncorrecta")
        self.assertEqual(self._post("ClaveSegura123").status_code, 302)

    def test_another_account_from_the_same_ip_is_not_locked(self):
        """El bloqueo es por (IP, email): no permite tumbar otra cuenta."""
        User.objects.create_user(
            email="otro@example.com", password="ClaveSegura123"
        )
        for _ in range(5):
            self._post("ClaveIncorrecta")
        respuesta = self._post("ClaveSegura123", email="otro@example.com")
        self.assertEqual(respuesta.status_code, 302)

    @override_settings(TRUST_PROXY_HEADERS=True)
    def test_rotating_the_ip_does_not_beat_the_email_limit(self):
        """Girar la IP (o falsificar X-Forwarded-For) no evade el limite."""
        User.objects.create_user(
            email="rotar@example.com", password="ClaveSegura123"
        )
        for i in range(20):
            self.client.post(
                reverse("accounts:login"),
                {"username": "rotar@example.com", "password": "ClaveIncorrecta"},
                headers={"x-forwarded-for": f"10.0.0.{i}"},
            )
        respuesta = self.client.post(
            reverse("accounts:login"),
            {"username": "rotar@example.com", "password": "ClaveSegura123"},
            headers={"x-forwarded-for": "10.0.0.99"},
        )
        self.assertEqual(respuesta.status_code, 429)


    def test_landing_is_public(self):
        response = self.client.get(reverse("landing"))
        self.assertEqual(response.status_code, 200)

    def test_home_redirects_authenticated_user_to_dashboard(self):
        User.objects.create_user(email="home@example.com", password="ClaveSegura123")
        self.client.login(username="home@example.com", password="ClaveSegura123")
        response = self.client.get(reverse("home"))
        self.assertRedirects(response, reverse("inventory:dashboard"))


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class SignupRateLimitTests(TestCase):
    """El alta abierta no puede usarse para crear miles de cuentas.

    Cada alta manda un correo: sin tope, el SMTP propio queda como relay
    de spam y el inventario de workspaces se llena de basura.
    """

    def setUp(self):
        cache.clear()

    def _post(self, email, **kwargs):
        # El alta deja la sesion iniciada: sin cerrar, el siguiente POST
        # entra como usuario logueado y la vista redirige antes de contar.
        self.client.logout()
        return self.client.post(
            reverse("accounts:signup"),
            {
                "email": email,
                "password1": "ClaveSegura123",
                "password2": "ClaveSegura123",
            },
            **kwargs,
        )

    @override_settings(SIGNUP_IP_LIMIT=2, SIGNUP_EMAIL_LIMIT=10)
    def test_se_bloquea_el_alta_repetida_desde_la_misma_ip(self):
        for i in range(2):
            self.assertEqual(self._post(f"alta{i}@example.com").status_code, 302)
        respuesta = self._post("alta3@example.com")
        self.assertEqual(respuesta.status_code, 429)
        self.assertContains(respuesta, "Demasiadas cuentas", status_code=429)

    @override_settings(SIGNUP_IP_LIMIT=10, SIGNUP_EMAIL_LIMIT=2)
    def test_se_bloquea_el_alta_repetida_del_mismo_email(self):
        self.assertEqual(self._post("mismo@example.com").status_code, 302)
        # El segundo intento choca con el email duplicado, pero igual cuenta.
        self.assertEqual(self._post("mismo@example.com").status_code, 200)
        respuesta = self._post("mismo@example.com")
        self.assertEqual(respuesta.status_code, 429)

    @override_settings(
        SIGNUP_IP_LIMIT=10, SIGNUP_EMAIL_LIMIT=10, TRUST_PROXY_HEADERS=True
    )
    def test_una_ip_distinta_no_se_bloquea(self):
        """El limite por IP no castiga a otra persona de la misma empresa."""
        for i in range(3):
            respuesta = self._post(
                f"otro{i}@example.com", headers={"x-forwarded-for": f"10.0.0.{i}"}
            )
            self.assertEqual(respuesta.status_code, 302)


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class WorkspaceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="ws@example.com", password="ClaveSegura123"
        )

    def test_active_workspace_is_created_on_demand(self):
        self.assertEqual(self.user.workspaces.count(), 0)
        workspace = self.user.get_active_workspace()
        self.assertIsNotNone(workspace)
        self.assertEqual(self.user.workspaces.count(), 1)

    def test_active_workspace_is_stable(self):
        first = self.user.get_active_workspace()
        second = self.user.get_active_workspace()
        self.assertEqual(first.pk, second.pk)

    def test_free_plan_limit(self):
        workspace = self.user.get_active_workspace()
        self.assertEqual(workspace.plan, Workspace.Plan.FREE)
        self.assertFalse(workspace.is_pro)
        self.assertIsNotNone(workspace.item_limit)

    def test_pro_plan_is_unlimited(self):
        workspace = self.user.get_active_workspace()
        workspace.plan = Workspace.Plan.PRO
        workspace.save()
        workspace.refresh_from_db()
        self.assertTrue(workspace.is_pro)
        self.assertIsNone(workspace.item_limit)
