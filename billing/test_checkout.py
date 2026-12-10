"""Prueba del checkout de punta a punta con payloads reales.

El servidor local replica la API de Flow (POST /payment/create y
GET /payment/getStatus) con las respuestas y el algoritmo de firma de la
documentacion oficial, de modo que el checkout completo se pueda probar sin
credenciales reales:

    upgrade -> checkout en la pasarela -> pago -> notificacion -> plan Pro

Los payloads son los de la documentacion oficial (ver billing/payloads.py),
no inventados: el bug que rompia Flow estaba en que 'status' es un entero y
'payer' es un string.
"""

import hashlib
import hmac
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Workspace
from billing.models import CheckoutSession, SubscriptionStatus
from billing.payloads import (
    FLOW_PAYMENT_STATUS_CANCELLED,
    FLOW_PAYMENT_STATUS_PAID,
    FLOW_PAYMENT_STATUS_PENDING,
    FLOW_PAYMENT_STATUS_REJECTED,
    FLOW_SUBSCRIPTION_ACTIVE,
    MP_NOTIFICATION_PAYMENT,
    MP_PAYMENT_APPROVED,
    MP_PAYMENT_IN_PROCESS,
    MP_PAYMENT_REJECTED,
)

User = get_user_model()

FLOW_API_KEY = "API-KEY-DE-PRUEBA"
FLOW_SECRET_KEY = "secreto-flow-de-prueba"
WEBHOOK_SECRET = "secreto-webhook-de-prueba"


class FakeFlowAPI:
    """Replica local de la API de Flow.

    Sirve POST /payment/create y GET /payment/getStatus con las respuestas
    documentadas en developers.flow.cl/api y verifica la firma de parametros
    igual que Flow, asi que una firma mal hecha devuelve 401.
    """

    def __init__(self, status_payload=None):
        self.status_payload = status_payload or dict(FLOW_PAYMENT_STATUS_PAID)
        self.checkout_url = "https://sandbox.flow.cl/pagar"
        self.token = "TOKEN-DE-PRUEBA-123"
        self.requests = []
        self.commerce_order = ""
        self.amount = ""
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self._server.server_address[1]}/api"

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *args):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    @staticmethod
    def _sign(params: dict) -> str:
        """Flow firma los parametros ordenados, sin la propia firma."""
        payload = {k: v for k, v in params.items() if k != "s"}
        return hmac.new(
            FLOW_SECRET_KEY.encode("utf-8"),
            "".join(f"{k}{payload[k]}" for k in sorted(payload)).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _handler(self):
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _json(self, payload, status=200):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length).decode("utf-8")
                params = dict(urllib.parse.parse_qsl(raw))
                path = self.path.split("?")[0]
                api.requests.append(("POST", path, params))
                if not path.endswith("/payment/create"):
                    self._json({"message": "not found"}, status=404)
                    return
                if not hmac.compare_digest(api._sign(params), params.get("s", "")):
                    self._json({"message": "invalid signature"}, status=401)
                    return
                api.commerce_order = params.get("commerceOrder", "")
                api.amount = params.get("amount", "")
                self._json(
                    {
                        "url": api.checkout_url,
                        "token": api.token,
                        "flowOrder": 8765456,
                    }
                )

            def do_GET(self):
                path = self.path.split("?")[0]
                query = dict(urllib.parse.parse_qsl(self.path.split("?")[1]))
                api.requests.append(("GET", path, query))
                if not path.endswith("/payment/getStatus"):
                    self._json({"message": "not found"}, status=404)
                    return
                if not hmac.compare_digest(api._sign(query), query.get("s", "")):
                    self._json({"message": "invalid signature"}, status=401)
                    return
                payload = dict(api.status_payload)
                if api.commerce_order:
                    # Flow devuelve el commerceOrder que se le mando.
                    payload["commerceOrder"] = api.commerce_order
                if api.amount:
                    # Y el monto de la orden creada.
                    payload["amount"] = int(api.amount)
                self._json(payload)

        return Handler


@override_settings(
    BILLING_PROVIDER="flow",
    BILLING_FLOW_API_KEY=FLOW_API_KEY,
    BILLING_FLOW_SECRET_KEY=FLOW_SECRET_KEY,
    BILLING_WEBHOOK_SECRET=WEBHOOK_SECRET,
)
class FlowCheckoutEndToEndTests(TestCase):
    """Checkout completo contra la replica de la API de Flow."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="flujo@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")
        self.client.login(username="flujo@example.com", password="ClaveSegura123")

    def _notificar(self, token: str):
        """La notificacion de Flow: POST form-urlencoded con el token."""
        return self.client.post(
            reverse("billing:webhook"),
            data=urllib.parse.urlencode({"token": token}),
            content_type="application/x-www-form-urlencoded",
        )

    def test_checkout_completo_activa_el_plan(self):
        """upgrade -> checkout -> pago -> notificacion -> plan Pro."""
        with FakeFlowAPI() as api:
            with override_settings(BILLING_FLOW_API_URL=api.base_url):
                # 1. El usuario pide pagar.
                response = self.client.post(reverse("billing:checkout"))
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith(api.checkout_url))
                self.assertIn(api.token, response["Location"])

                # 2. La app abrio el checkout con su propia referencia.
                session = CheckoutSession.objects.get(workspace=self.workspace)
                self.assertEqual(session.provider, "flow")
                self.assertEqual(session.external_id, api.token)
                self.assertEqual(session.status, CheckoutSession.Status.PENDING)

                create_call = [r for r in api.requests if r[0] == "POST"][0]
                self.assertEqual(create_call[2]["commerceOrder"], session.reference)
                self.assertEqual(create_call[2]["apiKey"], FLOW_API_KEY)
                self.assertEqual(create_call[2]["amount"], "9990")
                self.assertIn("urlConfirmation", create_call[2])

                # 3. Flow avisa que el pago quedo listo.
                notify = self._notificar(api.token)
                self.assertEqual(notify.status_code, 200)
                self.assertEqual(notify.json()["status"], "ok")

                # 4. El plan quedo Pro y la suscripcion activa.
                self.workspace.refresh_from_db()
                self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)
                subscription = SubscriptionStatus.objects.get(workspace=self.workspace)
                self.assertEqual(subscription.status, SubscriptionStatus.Status.ACTIVE)
                self.assertEqual(subscription.provider, "flow")
                session.refresh_from_db()
                self.assertEqual(session.status, CheckoutSession.Status.PAID)

    def test_pago_con_otro_email_aun_asigna_el_plan(self):
        """El pagador uso otro email: manda la referencia del checkout."""
        with FakeFlowAPI() as api:
            with override_settings(BILLING_FLOW_API_URL=api.base_url):
                self.client.post(reverse("billing:checkout"))
                notify = self._notificar(api.token)

        self.assertEqual(notify.status_code, 200)
        self.assertEqual(notify.json()["status"], "ok")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)

    def test_el_checkout_va_con_la_referencia_del_comercio(self):
        with FakeFlowAPI() as api:
            with override_settings(BILLING_FLOW_API_URL=api.base_url):
                self.client.post(reverse("billing:checkout"))
                session = CheckoutSession.objects.get(workspace=self.workspace)
        self.assertTrue(session.reference.startswith("gs-"))
        self.assertIn(str(self.workspace.pk), session.reference)


@override_settings(
    BILLING_PROVIDER="flow",
    BILLING_FLOW_API_KEY=FLOW_API_KEY,
    BILLING_FLOW_SECRET_KEY=FLOW_SECRET_KEY,
    BILLING_WEBHOOK_SECRET=WEBHOOK_SECRET,
)
class FlowRealPayloadTests(TestCase):
    """El webhook con el payload real de Flow (PaymentStatus)."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="real@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")
        self.client.login(username="real@example.com", password="ClaveSegura123")
        # El checkout real manda nuestra referencia al proveedor y Flow la
        # devuelve como 'commerceOrder': eso es lo que amarra el pago al
        # workspace sin depender del email del pagador.
        CheckoutSession.objects.create(
            workspace=self.workspace,
            provider="flow",
            reference=FLOW_PAYMENT_STATUS_PAID["commerceOrder"],
            external_id="token-real",
        )
        CheckoutSession.objects.create(
            workspace=self.workspace,
            provider="flow",
            reference=FLOW_SUBSCRIPTION_ACTIVE["external_subscription_id"],
            external_id="token-suscripcion",
        )

    def _notificar(self, payload: dict, token: str = "token-real"):
        with patch(
            "billing.webhooks._flow_get_status", return_value=payload
        ):
            return self.client.post(
                reverse("billing:webhook"),
                data=urllib.parse.urlencode({"token": token}),
                content_type="application/x-www-form-urlencoded",
            )

    def test_pagado_activa_el_plan(self):
        """status 2 (pagado) y 'payer' como STRING: el caso que fallaba."""
        response = self._notificar(FLOW_PAYMENT_STATUS_PAID)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)

    def test_rechazado_no_activa_el_plan(self):
        response = self._notificar(FLOW_PAYMENT_STATUS_REJECTED)
        self.assertEqual(response.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_cancelado_no_activa_el_plan(self):
        response = self._notificar(FLOW_PAYMENT_STATUS_CANCELLED)
        self.assertEqual(response.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_pendiente_no_toca_el_plan(self):
        response = self._notificar(FLOW_PAYMENT_STATUS_PENDING)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "pending")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_estado_como_texto_tambien_funciona(self):
        payload = dict(FLOW_PAYMENT_STATUS_PAID, status="2")
        response = self._notificar(payload)
        self.assertEqual(response.json()["status"], "ok")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)

    def test_payer_como_objeto_sigue_funcionando(self):
        """Formato alternativo: el pagador como objeto."""
        payload = dict(
            FLOW_PAYMENT_STATUS_PAID,
            payer={"email": "PPEREZ@GAMIL.COM"},
        )
        response = self._notificar(payload)
        self.assertEqual(response.json()["status"], "ok")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)

    def test_suscripcion_activa_guarda_el_fin_del_periodo(self):
        response = self._notificar(FLOW_SUBSCRIPTION_ACTIVE)
        self.assertEqual(response.json()["status"], "ok")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)
        subscription = SubscriptionStatus.objects.get(workspace=self.workspace)
        self.assertIsNotNone(subscription.current_period_end)
        self.assertEqual(subscription.current_period_end.year, 2018)

    def test_al_activar_sin_fin_de_periodo_se_asume_el_ciclo_del_plan(self):
        """Sin fin de periodo, un solo pago dejaria el Pro para siempre."""
        from django.utils import timezone

        response = self._notificar(FLOW_PAYMENT_STATUS_PAID)
        self.assertEqual(response.json()["status"], "ok")
        subscription = SubscriptionStatus.objects.get(workspace=self.workspace)
        self.assertIsNotNone(subscription.current_period_end)
        dias = (subscription.current_period_end - timezone.now()).days
        self.assertGreater(dias, 25)

    def test_referencia_desconocida_no_devuelve_500(self):
        """Regresion: 'payer' como STRING rompia el webhook con un 500."""
        payload = dict(FLOW_PAYMENT_STATUS_PAID, commerceOrder="sf-que-no-existe")
        response = self._notificar(payload, token="token-que-no-existe")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "unknown_customer")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_cancelar_no_baja_el_plan_si_el_periodo_pagado_sigue_vigente(self):
        """Cancelar antes de que termine el periodo no castiga al cliente."""
        from datetime import timedelta

        from django.utils import timezone

        self.workspace.plan = Workspace.Plan.PRO
        self.workspace.save(update_fields=["plan"])
        subscription = SubscriptionStatus.objects.create(
            workspace=self.workspace,
            status=SubscriptionStatus.Status.ACTIVE,
            current_period_end=timezone.now() + timedelta(days=15),
        )
        payload = dict(FLOW_PAYMENT_STATUS_PAID, status=4)
        response = self._notificar(payload)
        self.assertEqual(response.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)
        subscription.refresh_from_db()
        self.assertEqual(subscription.status, SubscriptionStatus.Status.CANCELLED)


class FlowNormalizerTests(TestCase):
    """El mapeo del payload real de Flow, sin pasar por la vista."""

    def test_payload_real_mapea_el_estado_numerico(self):
        from billing.webhooks import _normalize_flow

        with patch(
            "billing.webhooks._flow_get_status", return_value=FLOW_PAYMENT_STATUS_PAID
        ):
            normalized = _normalize_flow({"token": "abc123"})

        self.assertEqual(normalized["event"], "subscription.paid")
        self.assertEqual(normalized["email"], "pperez@gamil.com")
        self.assertEqual(normalized["reference"], "sf12377")

    def test_estado_rechazado_es_cancelacion(self):
        from billing.webhooks import _normalize_flow

        with patch(
            "billing.webhooks._flow_get_status",
            return_value=FLOW_PAYMENT_STATUS_REJECTED,
        ):
            normalized = _normalize_flow({"token": "abc123"})

        self.assertEqual(normalized["event"], "subscription.rejected")

    def test_estado_pendiente_no_activa_ni_cancela(self):
        from billing.webhooks import CANCELLATION_EVENTS, ACTIVATION_EVENTS
        from billing.webhooks import _normalize_flow

        with patch(
            "billing.webhooks._flow_get_status",
            return_value=FLOW_PAYMENT_STATUS_PENDING,
        ):
            normalized = _normalize_flow({"token": "abc123"})

        self.assertNotIn(normalized["event"], ACTIVATION_EVENTS)
        self.assertNotIn(normalized["event"], CANCELLATION_EVENTS)


class CheckoutHardeningTests(TestCase):
    """Endurecimientos del checkout y del webhook."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="duro@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")
        self.client.login(username="duro@example.com", password="ClaveSegura123")

    def _notificar(self, token: str):
        return self.client.post(
            reverse("billing:webhook"),
            data=urllib.parse.urlencode({"token": token}),
            content_type="application/x-www-form-urlencoded",
        )

    @override_settings(
        BILLING_PROVIDER="flow",
        BILLING_FLOW_API_KEY=FLOW_API_KEY,
        BILLING_FLOW_SECRET_KEY=FLOW_SECRET_KEY,
        CHECKOUT_RATE_LIMIT=3,
        CHECKOUT_RATE_WINDOW=3600,
    )
    def test_no_se_pueden_abrir_checkouts_sin_limite(self):
        """Cada checkout llama a la pasarela: sin tope se llenaria de pedidos."""
        with FakeFlowAPI() as api:
            with override_settings(BILLING_FLOW_API_URL=api.base_url):
                for _ in range(3):
                    response = self.client.post(reverse("billing:checkout"))
                    self.assertEqual(response.status_code, 302)
                response = self.client.post(reverse("billing:checkout"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Demasiados intentos de pago")

    @override_settings(
        BILLING_PROVIDER="flow",
        BILLING_FLOW_API_KEY=FLOW_API_KEY,
        BILLING_FLOW_SECRET_KEY=FLOW_SECRET_KEY,
    )
    def test_monto_distinto_al_del_checkout_no_activa_el_plan(self):
        """Pagar 1 peso no puede abrir un plan de 9990."""
        with FakeFlowAPI() as api:
            with override_settings(BILLING_FLOW_API_URL=api.base_url):
                self.client.post(reverse("billing:checkout"))
                # La pasarela informa un monto distinto al del checkout.
                api.amount = "1"
                notify = self._notificar(api.token)

        self.assertEqual(notify.status_code, 200)
        self.assertEqual(notify.json()["status"], "amount_mismatch")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    @override_settings(
        BILLING_PROVIDER="flow",
        BILLING_FLOW_API_KEY=FLOW_API_KEY,
        BILLING_FLOW_SECRET_KEY=FLOW_SECRET_KEY,
    )
    def test_url_insegura_del_proveedor_se_rechaza(self):
        """La url de redireccion tiene que ser https."""
        with FakeFlowAPI() as api:
            api.checkout_url = "http://sandbox.flow.cl/pagar"
            with override_settings(BILLING_FLOW_API_URL=api.base_url):
                response = self.client.post(reverse("billing:checkout"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "url no confiable")


    @override_settings(
        BILLING_PROVIDER="flow",
        BILLING_FLOW_API_KEY=FLOW_API_KEY,
        BILLING_FLOW_SECRET_KEY=FLOW_SECRET_KEY,
    )
    def test_url_de_otro_dominio_se_rechaza(self):
        """Un host que imita al proveedor no puede capturar el pago."""
        with FakeFlowAPI() as api:
            api.checkout_url = "https://flow.cl.evil.com/pagar"
            with override_settings(BILLING_FLOW_API_URL=api.base_url):
                response = self.client.post(reverse("billing:checkout"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "url no confiable")


@override_settings(BILLING_WEBHOOK_SECRET=WEBHOOK_SECRET, BILLING_PROVIDER="lemonsqueezy")
class NumericReferenceTests(TestCase):
    """Una referencia numerica no puede abrir el plan de otra cuenta."""

    def setUp(self):
        cache.clear()
        self.atacante = User.objects.create_user(
            email="atacante@example.com", password="ClaveSegura123"
        )
        self.victima = User.objects.create_user(
            email="victima@example.com", password="ClaveSegura123"
        )
        self.workspace_atacante = Workspace.objects.create(owner=self.atacante, name="A")
        self.workspace_victima = Workspace.objects.create(owner=self.victima, name="B")

    def test_referencia_numerica_no_afecta_a_otro_workspace(self):
        body = json.dumps(
            {
                "meta": {"event_name": "order_created"},
                "attributes": {
                    "user_email": "atacante@example.com",
                    "reference": str(self.workspace_victima.pk),
                },
            }
        ).encode("utf-8")
        signature = hmac.new(
            WEBHOOK_SECRET.encode("utf-8"), body, hashlib.sha256
        ).hexdigest()
        response = self.client.post(
            reverse("billing:webhook"),
            data=body,
            content_type="application/json",
            headers={"X-Signature": signature},
        )
        self.assertEqual(response.status_code, 200)
        self.workspace_victima.refresh_from_db()
        self.assertEqual(self.workspace_victima.plan, Workspace.Plan.FREE)


@override_settings(
    BILLING_PROVIDER="flow",
    BILLING_FLOW_API_KEY=FLOW_API_KEY,
    BILLING_FLOW_SECRET_KEY=FLOW_SECRET_KEY,
    BILLING_WEBHOOK_SECRET=WEBHOOK_SECRET,
)
class ExpireSubscriptionsTests(TestCase):
    """El comando que baja a free las suscripciones vencidas."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="vencida@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")
        self.workspace.plan = Workspace.Plan.PRO
        self.workspace.save(update_fields=["plan"])

    def test_suscripcion_cancelada_y_vencida_baja_a_free(self):
        from datetime import timedelta

        from django.utils import timezone

        SubscriptionStatus.objects.create(
            workspace=self.workspace,
            status=SubscriptionStatus.Status.CANCELLED,
            current_period_end=timezone.now() - timedelta(days=1),
        )
        call_command("expire_subscriptions")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_suscripcion_sin_fin_de_periodo_antigua_se_venece(self):
        """Las creadas antes del control de periodo tampoco viven para siempre."""
        from datetime import timedelta

        from django.utils import timezone

        subscription = SubscriptionStatus.objects.create(
            workspace=self.workspace,
            status=SubscriptionStatus.Status.ACTIVE,
            current_period_end=None,
        )
        SubscriptionStatus.objects.filter(pk=subscription.pk).update(
            created_at=timezone.now() - timedelta(days=40)
        )
        call_command("expire_subscriptions")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_suscripcion_vigente_no_se_toca(self):
        from datetime import timedelta

        from django.utils import timezone

        SubscriptionStatus.objects.create(
            workspace=self.workspace,
            status=SubscriptionStatus.Status.ACTIVE,
            current_period_end=timezone.now() + timedelta(days=15),
        )
        call_command("expire_subscriptions")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)


@override_settings(
    BILLING_WEBHOOK_SECRET=WEBHOOK_SECRET,
    BILLING_PROVIDER="mercadopago",
    BILLING_MP_ACCESS_TOKEN="APP_USR-token",
)
class MercadoPagoRealPayloadTests(TestCase):
    """La notificacion real de Mercado Pago (topic + action + API)."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="mp@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")
        self.client.login(username="mp@example.com", password="ClaveSegura123")
        # El checkout manda 'external_reference'; la API lo devuelve y es lo
        # que amarra el pago al workspace.
        CheckoutSession.objects.create(
            workspace=self.workspace,
            provider="mercadopago",
            reference=MP_PAYMENT_APPROVED["external_reference"],
            external_id="999999999",
        )

    def _headers(self, data_id: str, request_id: str) -> dict:
        import time

        ts = str(int(time.time() * 1000))
        manifest = f"id:{data_id};request-id:{request_id};ts:{ts};"
        signature = hmac.new(
            WEBHOOK_SECRET.encode("utf-8"), manifest.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return {
            "x-signature": f"ts={ts},v1={signature}",
            "x-request-id": request_id,
        }

    def _post(self, payment: dict, notification: dict = None):
        body = json.dumps(notification or MP_NOTIFICATION_PAYMENT).encode("utf-8")
        headers = self._headers("999999999", "req-1")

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
            return self.client.post(
                reverse("billing:webhook") + "?data.id=999999999",
                data=body,
                content_type="application/json",
                headers=headers,
            )

    def test_pago_aprobado_activa_el_plan(self):
        response = self._post(MP_PAYMENT_APPROVED)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.PRO)

    def test_pago_rechazado_no_activa_el_plan(self):
        response = self._post(MP_PAYMENT_REJECTED)
        self.assertEqual(response.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_pago_en_proceso_no_toca_el_plan(self):
        response = self._post(MP_PAYMENT_IN_PROCESS)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "pending")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_pago_reembolsado_no_deja_el_plan_activo(self):
        response = self._post(dict(MP_PAYMENT_APPROVED, status="refunded"))
        self.assertEqual(response.status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_estado_desconocido_no_activa_el_plan(self):
        """El 'action' del cuerpo no va firmado: no puede decidir la activacion."""
        response = self._post(dict(MP_PAYMENT_APPROVED, status="in_mediation"))
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.json()["status"], "ok")
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)

    def test_data_id_del_cuerpo_distinto_del_firmado_se_rechaza(self):
        """La firma cubre el id del query: el del cuerpo no se puede cambiar."""
        notification = dict(MP_NOTIFICATION_PAYMENT)
        notification["data"] = {"id": "111111111"}
        response = self._post(MP_PAYMENT_APPROVED, notification=notification)
        self.assertEqual(response.status_code, 400)
        self.workspace.refresh_from_db()
        self.assertEqual(self.workspace.plan, Workspace.Plan.FREE)
