"""Tests for the paywall and the billing webhook."""

import hashlib
import hmac
import json
import time

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Workspace
from billing.models import SubscriptionStatus
from billing.webhooks import flow_signature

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

    def test_checkout_button_disabled_without_configured_url(self):
        response = self.client.get(reverse("billing:upgrade"))
        self.assertFalse(response.context["checkout_configured"])
        self.assertContains(response, "Checkout no configurado")

    @override_settings(BILLING_CHECKOUT_URL="https://pago.example.cl/checkout")
    def test_checkout_button_links_to_configured_url(self):
        response = self.client.get(reverse("billing:upgrade"))
        self.assertTrue(response.context["checkout_configured"])
        self.assertContains(response, "https://pago.example.cl/checkout")

    @override_settings(BILLING_CHECKOUT_URL="javascript:alert(1)")
    def test_non_http_checkout_url_is_rejected(self):
        """La URL viene de la configuracion, pero se renderiza como href."""
        response = self.client.get(reverse("billing:upgrade"))
        self.assertFalse(response.context["checkout_configured"])
        self.assertNotContains(response, "javascript:alert")


class ManualProActivationTests(TestCase):
    """El endpoint de activacion manual solo existe para demostraciones."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="demo@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")
        self.client.login(username="demo@example.com", password="ClaveSegura123")

    def test_button_hidden_when_flag_is_off(self):
        response = self.client.get(reverse("billing:upgrade"))
        self.assertFalse(response.context["allow_manual_activation"])
        self.assertNotContains(response, "Activar Pro manualmente")

    @override_settings(ALLOW_MANUAL_PRO_ACTIVATION=True)
    def test_button_visible_when_flag_is_on(self):
        response = self.client.get(reverse("billing:upgrade"))
        self.assertTrue(response.context["allow_manual_activation"])
        self.assertContains(response, "Activar Pro manualmente")

    @override_settings(ALLOW_MANUAL_PRO_ACTIVATION=True)
    def test_post_activates_pro(self):
        response = self.client.post(reverse("billing:activate_pro"))
        self.assertEqual(response.status_code, 302)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)

    @override_settings(ALLOW_MANUAL_PRO_ACTIVATION=True)
    def test_get_does_not_activate(self):
        response = self.client.get(reverse("billing:activate_pro"))
        self.assertEqual(response.status_code, 405)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_disabled_by_default(self):
        """Con el flag apagado el endpoint no existe: 404, no 405."""
        response = self.client.post(reverse("billing:activate_pro"))
        self.assertEqual(response.status_code, 404)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_requires_login(self):
        self.client.logout()
        response = self.client.post(reverse("billing:activate_pro"))
        self.assertEqual(response.status_code, 302)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)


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

    def test_empty_secret_fails_closed(self):
        with override_settings(BILLING_WEBHOOK_SECRET=""):
            response = self._post(
                {
                    "meta": {"event_name": "order_created"},
                    "attributes": {"user_email": "pago@example.com"},
                }
            )
        self.assertEqual(response.status_code, 400)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)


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
        timestamp = str(int(time.time()))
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


@override_settings(BILLING_WEBHOOK_SECRET=SECRET, BILLING_PROVIDER="mercadopago")
class MercadoPagoWebhookTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="mp@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")

    def _headers(self, data_id: str, request_id: str, ts: str = None) -> dict:
        # Mercado Pago manda la marca de tiempo en milisegundos.
        ts = ts or str(int(time.time() * 1000))
        manifest = f"id:{data_id};request-id:{request_id};ts:{ts};"
        signature = hmac.new(
            SECRET.encode("utf-8"), manifest.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        # The Django test client prefixes "HTTP_" itself, so plain
        # header names are what it expects here.
        return {
            "x-signature": f"ts={ts},v1={signature}",
            "x-request-id": request_id,
        }

    def test_valid_signature_without_credentials_is_server_error(self):
        """A valid signature with no access token is our fault, not theirs."""
        body = json.dumps(
            {
                "type": "subscription_authorized_payment",
                "data": {"id": "999888"},
            }
        ).encode("utf-8")
        headers = self._headers("999888", "req-1")
        response = self.client.post(
            reverse("billing:webhook") + "?data.id=999888",
            data=body,
            content_type="application/json",
            headers=headers,
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "misconfigured")

    @override_settings(BILLING_MP_ACCESS_TOKEN="APP_USR-token")
    def test_valid_signature_with_payment_lookup_activates_pro(self):
        body = json.dumps(
            {
                "type": "subscription_authorized_payment",
                "data": {"id": "999888"},
            }
        ).encode("utf-8")
        headers = self._headers("999888", "req-1")

        payment = {
            "id": 999888,
            "status": "approved",
            "payer": {"email": "mp@example.com"},
        }

        class FakeResponse:
            def __init__(self, payload):
                self._payload = payload

            def read(self):
                return json.dumps(self._payload).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch(
            "billing.webhooks.urllib.request.urlopen",
            return_value=FakeResponse(payment),
        ):
            response = self.client.post(
                reverse("billing:webhook") + "?data.id=999888",
                data=body,
                content_type="application/json",
                headers=headers,
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)

    def test_invalid_signature_is_rejected(self):
        body = json.dumps(
            {"type": "subscription_authorized_payment", "data": {"id": "1"}}
        ).encode("utf-8")
        headers = self._headers("1", "req-1", "1700000000000")
        headers["x-signature"] = "ts=1700000000000,v1=invalida"
        response = self.client.post(
            reverse("billing:webhook") + "?data.id=1",
            data=body,
            content_type="application/json",
            headers=headers,
        )
        self.assertEqual(response.status_code, 400)


class FlowSignatureTests(TestCase):
    def test_signature_matches_documented_algorithm(self):
        # Flow sorts parameters alphabetically and concatenates key+value.
        params = {"apiKey": "XXXX-XXXX", "currency": "CLP", "amount": "5000"}
        expected = hmac.new(
            b"secreto", b"amount5000apiKeyXXXX-XXXXcurrencyCLP", hashlib.sha256
        ).hexdigest()
        self.assertEqual(flow_signature(params, "secreto"), expected)


@override_settings(BILLING_WEBHOOK_SECRET=SECRET, BILLING_PROVIDER="stripe")
class WebhookReplayTests(TestCase):
    """Una notificacion capturada no se puede reenviar para siempre."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="replay@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")

    def _post(self, timestamp):
        body = json.dumps(
            {
                "type": "checkout.session.completed",
                "attributes": {"email": "replay@example.com"},
            }
        ).encode("utf-8")
        signature = hmac.new(
            SECRET.encode("utf-8"),
            f"{timestamp}.".encode("utf-8") + body,
            hashlib.sha256,
        ).hexdigest()
        return self.client.post(
            reverse("billing:webhook"),
            data=body,
            content_type="application/json",
            headers={"Stripe-Signature": f"t={timestamp},v1={signature}"},
        )

    def test_fresh_notification_is_accepted(self):
        response = self._post(str(int(time.time())))
        self.assertEqual(response.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)

    def test_replayed_notification_is_rejected(self):
        """La firma sigue siendo valida, pero la notificacion es vieja."""
        response = self._post(str(int(time.time()) - 3600))
        self.assertEqual(response.status_code, 400)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)


@override_settings(
    BILLING_WEBHOOK_SECRET=SECRET, BILLING_PROVIDER="lemonsqueezy", WEBHOOK_RATE_LIMIT=5
)
class WebhookRateLimitTests(TestCase):
    """El webhook es publico: no puede usarse para inundar la app."""

    def setUp(self):
        cache.clear()

    def test_flooding_the_webhook_is_throttled(self):
        body = json.dumps(
            {
                "meta": {"event_name": "order_created"},
                "attributes": {"user_email": "nadie@example.com"},
            }
        ).encode("utf-8")
        signature = hmac.new(SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()

        estados = []
        for _ in range(8):
            response = self.client.post(
                reverse("billing:webhook"),
                data=body,
                content_type="application/json",
                headers={"X-Signature": signature},
            )
            estados.append(response.status_code)

        self.assertIn(429, estados)
        self.assertEqual(estados[-1], 429)
