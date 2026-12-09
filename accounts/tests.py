"""Tests for registration, login and workspace creation."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Workspace

User = get_user_model()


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


class AccessControlTests(TestCase):
    def test_dashboard_requires_login(self):
        response = self.client.get(reverse("inventory:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_landing_is_public(self):
        response = self.client.get(reverse("landing"))
        self.assertEqual(response.status_code, 200)

    def test_home_redirects_authenticated_user_to_dashboard(self):
        User.objects.create_user(email="home@example.com", password="ClaveSegura123")
        self.client.login(username="home@example.com", password="ClaveSegura123")
        response = self.client.get(reverse("home"))
        self.assertRedirects(response, reverse("inventory:dashboard"))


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
