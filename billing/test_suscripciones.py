"""Tests de los avisos de suscripcion (vencimiento y baja).

El cobro es de un periodo y la renovacion no es automatica: sin avisos, el
cliente se queda sin Pro sin enterarse. Estos tests fijan que el aviso se
manda una vez por periodo, que no se manda antes de tiempo y que la baja
tambien avisa.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Workspace
from billing.models import SubscriptionStatus

User = get_user_model()

HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class ExpiryNoticeTests(TestCase):
    """El aviso de vencimiento: una vez por periodo pagado."""

    def setUp(self):
        self.owner = User.objects.create_user(
            email="dueno@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.owner, name="Mi Espacio")

    def _suscripcion(self, dias_para_vencer, status=SubscriptionStatus.Status.ACTIVE):
        subscription = SubscriptionStatus.objects.create(
            workspace=self.workspace,
            status=status,
            provider="flow",
            current_period_end=timezone.now() + timedelta(days=dias_para_vencer),
        )
        return subscription

    def _avisar(self, dias=7):
        call_command("notify_expiring_subscriptions", "--days", str(dias))

    def test_avisa_cuando_el_plan_esta_por_vencer(self):
        self._suscripcion(3)
        self._avisar()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            mail.outbox[0].subject, "Tu plan Pro de GearStack está por vencer"
        )
        self.assertIn("dueno@example.com", mail.outbox[0].to)

    def test_no_avisa_temprano_demasiado(self):
        self._suscripcion(30)
        self._avisar()
        self.assertEqual(len(mail.outbox), 0)

    def test_no_repite_el_aviso_en_el_mismo_periodo(self):
        self._suscripcion(3)
        self._avisar()
        self._avisar()
        self.assertEqual(len(mail.outbox), 1)

    def test_despues_de_renovar_vuelve_a_avisar(self):
        subscription = self._suscripcion(3)
        self._avisar()
        self.assertEqual(len(mail.outbox), 1)

        # Renovacion: el periodo pagado se corre 30 dias. Todavia no avisa,
        # porque el periodo nuevo esta lejos de su fin.
        subscription.current_period_end = timezone.now() + timedelta(days=33)
        subscription.save(update_fields=["current_period_end"])
        self._avisar()
        self.assertEqual(len(mail.outbox), 1)

        # Cuando el nuevo periodo entra en la ventana, avisa de nuevo.
        subscription.current_period_end = timezone.now() + timedelta(days=3)
        subscription.save(update_fields=["current_period_end"])
        self._avisar()
        self.assertEqual(len(mail.outbox), 2)

    def test_el_correo_no_lleva_la_contrasena(self):
        self._suscripcion(3)
        self._avisar()
        self.assertNotIn("ClaveSegura123", mail.outbox[0].body)

    def test_el_enlace_de_renovacion_va_al_upgrade(self):
        self._suscripcion(3)
        self._avisar()
        self.assertIn("/billing/upgrade/", mail.outbox[0].body)


@override_settings(PASSWORD_HASHERS=HASHER_RAPIDO)
class ExpiryCommandTests(TestCase):
    """La baja a free avisa al titular."""

    def setUp(self):
        self.owner = User.objects.create_user(
            email="dueno@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.owner, name="Mi Espacio")

    def _suscripcion(self, status, dias):
        return SubscriptionStatus.objects.create(
            workspace=self.workspace,
            status=status,
            provider="flow",
            current_period_end=timezone.now() + timedelta(days=dias),
        )

    def test_la_baja_avisa_al_titular(self):
        self._suscripcion(SubscriptionStatus.Status.ACTIVE, -1)
        call_command("expire_subscriptions")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(
            mail.outbox[0].subject, "Tu plan Pro de GearStack se apagó"
        )
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_una_cancelacion_no_avisa(self):
        """Si el cliente cancelo, no se le pide que renueve."""
        self._suscripcion(SubscriptionStatus.Status.CANCELLED, -1)
        call_command("expire_subscriptions")
        self.assertEqual(len(mail.outbox), 0)

    def test_no_repite_el_aviso_de_baja(self):
        self._suscripcion(SubscriptionStatus.Status.ACTIVE, -1)
        call_command("expire_subscriptions")
        call_command("expire_subscriptions")
        self.assertEqual(len(mail.outbox), 1)
