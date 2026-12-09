"""Tests for the paywall and the billing webhook."""

import hashlib
import hmac
import json

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Workspace
from billing.models import SubscriptionStatus

User = get_user_model()

SECRET = "secreto-de-prueba"


class UpgradePageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="up@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")
        self.client.login(username="up@example.com", password="ClaveSegura123")

    def test_upgrade_page_renders(self):
        response = self.client.get(reverse("billing:upgrade"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Pro")

    def test_upgrade_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("billing:upgrade"))
        self.assertEqual(response.status_code, 302)


@override_settings(BILLING_WEBHOOK_SECRET=SECRET, BILLING_PROVIDER="lemonsqueezy")
class WebhookTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="pago@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")

    def _post(self, payload: dict, signature: str = None):
        body = json.dumps(payload).encode("utf-8")
        if signature is None:
            signature = hmac.new(
                SECRET.encode("utf-8"), body, hashlib.sha256
            ).hexdigest()
        return self.client.post(
            reverse("billing:webhook"), data=body, content_type="application/json",
            headers={"X-Signature": signature},
        )

    def test_valid_payment_activates_pro(self):
        response = self._post(
            {
                "meta": {"event_name": "order_created"},
                "attributes": {"user_email": "pago@example.com", "id": "12345"},
            }
        )
        self.assertEqual(response.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)
        subscription = SubscriptionStatus.objects.get(workspace=self.workspace)
        self.assertEqual(subscription.status, SubscriptionStatus.Status.ACTIVE)
        self.assertEqual(subscription.external_id, "12345")

    def test_invalid_signature_is_rejected(self):
        response = self._post(
            {
                "meta": {"event_name": "order_created"},
                "attributes": {"user_email": "pago@example.com"},
            },
            signature="firma-invalida",
        )
        self.assertEqual(response.status_code, 400)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_cancellation_downgrades_to_free(self):
        self.workspace.plan = Workspace.Plan.PRO
        self.workspace.save()
        response = self._post(
            {
                "meta": {"event_name": "subscription_cancelled"},
                "attributes": {"user_email": "pago@example.com"},
            }
        )
        self.assertEqual(response.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_unknown_customer_is_ignored(self):
        response = self._post(
            {
                "meta": {"event_name": "order_created"},
                "attributes": {"user_email": "nadie@example.com"},
            }
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_get_is_not_allowed(self):
        response = self.client.get(reverse("billing:webhook"))
        self.assertEqual(response.status_code, 405)


@override_settings(BILLING_WEBHOOK_SECRET=SECRET, BILLING_PROVIDER="stripe")
class StripeWebhookTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="stripe@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")

    def test_valid_stripe_signature_activates_pro(self):
        body = json.dumps(
            {
                "type": "checkout.session.completed",
                "attributes": {"email": "stripe@example.com"},
            }
        ).encode("utf-8")
        timestamp = "1700000000"
        signature = hmac.new(
            SECRET.encode("utf-8"),
            f"{timestamp}.".encode("utf-8") + body,
            hashlib.sha256,
        ).hexdigest()
        response = self.client.post(
            reverse("billing:webhook"),
            data=body,
            content_type="application/json",
            headers={"Stripe-Signature": f"t={timestamp},v1={signature}"},
        )
        self.assertEqual(response.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)
