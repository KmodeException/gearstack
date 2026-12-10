"""Billing webhook handling.

Each payment gateway signs or authenticates its notifications differently, so
this module keeps one adapter per provider and normalises the result to a
common shape:

    {"event": str, "email": str, "external_id": str, "period_end": datetime}

Providers supported
-------------------
* 'mercadopago'  - HMAC-SHA256 over a manifest built from the request
                     (header 'x-signature: ts=..,v1=..'). The customer email is
                     not part of the notification, so the payment is fetched
                     from the API.
* 'flow'         - Flow does NOT sign the webhook body. It sends a form
                     post with a 'token'; the safe pattern is to call back to
                     the Flow API with that token and read the truth there.
* 'lemonsqueezy' - HMAC-SHA256 hex of the raw body in 'X-Signature'.
                     Kept for merchants that already had a store (the platform
                     stops processing payments on 2027-03-31).
* 'stripe'      - 'Stripe-Signature: t=..,v1=..' over ts + dot + body.

If BILLING_WEBHOOK_SECRET is empty every adapter fails closed.
"""

import hashlib
import hmac
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone as dt_timezone

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.models import Workspace
from gearstack_core.throttling import client_ip, hit, make_key

from .models import SubscriptionStatus

logger = logging.getLogger(__name__)

# Events that mean "the customer paid".
ACTIVATION_EVENTS = {
    "order_created",
    "subscription_created",
    "subscription_updated",
    "subscription_resumed",
    "checkout.session.completed",
    "invoice.paid",
    "payment.approved",
    "subscription_authorized_payment",
    "payment.status_changed.approved",
    "subscription.activated",
}

# Events that mean "the customer stopped paying".
CANCELLATION_EVENTS = {
    "subscription_cancelled",
    "subscription_expired",
    "subscription_paused",
    "checkout.session.expired",
    "invoice.payment_failed",
    "payment.cancelled",
    "subscription_canceled",
    "subscription.deactivated",
    "payment.status_changed.rejected",
}


class SignatureError(Exception):
    """Raised when a notification cannot be authenticated."""


class ProviderMisconfigured(Exception):
    """Raised when the server is missing credentials to handle a notification.

    This is our fault, not the provider's, so it must not be answered with
    400: the provider would treat that as a permanent rejection and stop
    retrying.
    """


# ---------------------------------------------------------------------------
# Signature helpers
# ---------------------------------------------------------------------------
def _secret():
    secret = settings.BILLING_WEBHOOK_SECRET
    if not secret:
        logger.warning("BILLING_WEBHOOK_SECRET not set; rejecting webhook.")
        raise SignatureError("no secret configured")
    return secret


def _hmac_hex(secret: str, message: str) -> str:
    return hmac.new(
        secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _check_timestamp(raw: str) -> None:
    """Rechaza notificaciones cuya marca de tiempo es antigua.

    Sin esta ventana, una notificacion capturada se podria reenviar para
    siempre y dejar (o volver a dejar) un workspace en Pro sin que nadie
    pague. Solo se aplica donde la marca de tiempo forma parte de lo
    firmado: asi un atacante no puede "refrescarla" sin conocer el secreto.
    """
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise SignatureError("timestamp ilegible")
    # Mercado Pago manda milisegundos y Stripe segundos.
    if value > 100_000_000_000:
        value //= 1000
    tolerance = getattr(settings, "WEBHOOK_TIMESTAMP_TOLERANCE", 300)
    if abs(int(time.time()) - value) > tolerance:
        raise SignatureError("notificacion fuera de la ventana de tiempo")


def _verify_lemon_squeezy(payload: bytes, headers) -> None:
    """X-Signature = HMAC-SHA256 hex of the raw body."""
    signature = headers.get("X-Signature", "")
    body = payload.decode("utf-8", "replace")
    if not hmac.compare_digest(_hmac_hex(_secret(), body), signature):
        raise SignatureError("lemon squeezy signature mismatch")
    # Lemon Squeezy no firma la marca de tiempo, pero la envia: si esta
    # presente se usa para descartar notificaciones reenviadas. Al no estar
    # firmada, un atacante con el cuerpo capturado podria actualizarla; por
    # eso esta pasarela queda solo para tiendas ya abiertas.
    timestamp = headers.get("X-Signature-Timestamp", "")
    if timestamp:
        _check_timestamp(timestamp)


def _verify_stripe(payload: bytes, headers) -> None:
    """Stripe-Signature: t=<ts>,v1=<hmac> over ts + dot + body."""
    header = headers.get("Stripe-Signature", "")
    parts = dict(
        piece.split("=", 1) for piece in header.split(",") if "=" in piece
    )
    timestamp, signature = parts.get("t"), parts.get("v1")
    if not timestamp or not signature:
        raise SignatureError("stripe signature header incomplete")
    body = payload.decode("utf-8", "replace")
    expected = _hmac_hex(_secret(), f"{timestamp}.{body}")
    if not hmac.compare_digest(expected, signature):
        raise SignatureError("stripe signature mismatch")
    # El ts forma parte de lo firmado: solo el proveedor puede moverlo.
    _check_timestamp(timestamp)


def _verify_mercadopago(payload: bytes, headers, data_id: str = "") -> None:
    """Verify the x-signature header of a Mercado Pago notification.

    Manifest template: id:<data.id>;request-id:<x-request-id>;ts:<ts>;
    Pairs whose value is absent are omitted from the manifest.
    """
    header = headers.get("x-signature", "")
    parts = dict(
        piece.strip().split("=", 1) for piece in header.split(",") if "=" in piece
    )
    timestamp, signature = parts.get("ts"), parts.get("v1")
    if not signature:
        raise SignatureError("mercadopago signature header incomplete")
    if not timestamp:
        # Sin ts no se puede descartar una notificacion reenviada: se
        # rechaza en vez de aceptarla sin proteccion.
        raise SignatureError("mercadopago signature header without ts")

    request_id = headers.get("x-request-id", "")
    manifest = ""
    if data_id:
        manifest += f"id:{data_id};"
    if request_id:
        manifest += f"request-id:{request_id};"
    if timestamp:
        manifest += f"ts:{timestamp};"

    if not hmac.compare_digest(_hmac_hex(_secret(), manifest), signature):
        raise SignatureError("mercadopago signature mismatch")
    # El ts forma parte del manifiesto firmado.
    _check_timestamp(timestamp)


def flow_signature(params: dict, secret_key: str) -> str:
    """Sign Flow API parameters.

    Flow sorts the parameters alphabetically, concatenates them as
    key1value1key2value2 and signs that string with HMAC-SHA256 using the
    SecretKey as the key.
    """
    to_sign = "".join(f"{key}{params[key]}" for key in sorted(params))
    return _hmac_hex(secret_key, to_sign)


# ---------------------------------------------------------------------------
# Payload readers
# ---------------------------------------------------------------------------
def _read_json(payload: bytes) -> dict:
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SignatureError(f"invalid json: {exc}") from exc
    return data if isinstance(data, dict) else {}


def _first(*values):
    for value in values:
        if value:
            return value
    return ""


def _extract_email(data: dict) -> str:
    """Pull the customer email out of a provider payload."""
    attributes = data.get("attributes") or {}
    meta = data.get("meta") or {}
    custom_data = meta.get("custom_data") or {}
    inner = (data.get("data") or {}).get("attributes") or {}
    payer = data.get("payer") or {}
    customer = data.get("customer") or {}

    email = _first(
        attributes.get("user_email"),
        attributes.get("email"),
        custom_data.get("email"),
        meta.get("user_email"),
        inner.get("email"),
        payer.get("email"),
        customer.get("email"),
        data.get("email"),
        data.get("payer_email"),
    )
    return str(email).strip().lower()


def _extract_external_id(data: dict) -> str:
    attributes = data.get("attributes") or {}
    inner = data.get("data") or {}
    return str(
        _first(
            attributes.get("id"),
            attributes.get("subscription_id"),
            inner.get("id"),
            data.get("id"),
        )
    )


def _extract_period_end(data: dict):
    attributes = data.get("attributes") or {}
    raw = _first(
        attributes.get("current_period_end"),
        attributes.get("ends_at"),
        attributes.get("renews_at"),
    )
    if not raw:
        return None
    try:
        return datetime.fromtimestamp(int(raw), tz=dt_timezone.utc)
    except (TypeError, ValueError, OSError):
        return None


def _event_name(data: dict) -> str:
    meta = data.get("meta") or {}
    return str(
        _first(
            meta.get("event_name"),
            data.get("type"),
            data.get("action"),
            data.get("event"),
        )
    ).strip().lower()


# ---------------------------------------------------------------------------
# Flow: token + callback to the API
# ---------------------------------------------------------------------------
def _flow_get_status(token: str) -> dict:
    """Ask Flow for the real payment data. Flow does not sign webhooks."""
    api_key = getattr(settings, "BILLING_FLOW_API_KEY", "")
    secret_key = getattr(settings, "BILLING_FLOW_SECRET_KEY", "")
    if not api_key or not secret_key:
        raise ProviderMisconfigured("flow credentials not configured")

    params = {"apiKey": api_key, "token": token}
    params["s"] = flow_signature(params, secret_key)

    url = getattr(
        settings, "BILLING_FLOW_API_URL", "https://api.flow.cl/api"
    ).rstrip("/") + "/payment/getStatus?" + urllib.parse.urlencode(params)

    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise ProviderMisconfigured(f"flow status call failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Mercado Pago: fetch the payment to learn who paid
# ---------------------------------------------------------------------------
def _mercadopago_get_payment(payment_id: str) -> dict:
    access_token = getattr(settings, "BILLING_MP_ACCESS_TOKEN", "")
    if not access_token:
        raise ProviderMisconfigured("BILLING_MP_ACCESS_TOKEN not configured")

    url = f"https://api.mercadopago.com/v1/payments/{urllib.parse.quote(payment_id)}"
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise ProviderMisconfigured(f"mercadopago payment lookup failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Provider adapters
# ---------------------------------------------------------------------------
def _normalize_flow(form: dict) -> dict:
    token = form.get("token", "")
    status = _flow_get_status(token)
    return {
        "event": f"subscription.{status.get('status', 'unknown')}",
        "email": _first(
            (status.get("payer") or {}).get("email"),
            status.get("subject"),
            status.get("email"),
        ),
        "external_id": _first(status.get("token"), token),
        "period_end": None,
    }


def _normalize_mercadopago(data: dict, headers) -> dict:
    event = _event_name(data)
    inner = data.get("data") or {}
    payment_id = str(inner.get("id") or "")

    email = _extract_email(data)
    if not email and payment_id:
        payment = _mercadopago_get_payment(payment_id)
        email = _first(
            (payment.get("payer") or {}).get("email"),
            payment.get("email"),
        )
        external_id = _first(payment.get("id"), payment_id)
    else:
        external_id = _first(payment_id, _extract_external_id(data))

    return {
        "event": event,
        "email": email,
        "external_id": external_id,
        "period_end": None,
    }


def _normalize_generic(data: dict) -> dict:
    return {
        "event": _event_name(data),
        "email": _extract_email(data),
        "external_id": _extract_external_id(data),
        "period_end": _extract_period_end(data),
    }


def _handle(provider: str, payload: bytes, headers, data_id: str = "") -> dict:
    """Authenticate the notification and return the normalised payment data."""
    if provider == "mercadopago":
        # Mercado Pago sends data.id as a query parameter.
        _verify_mercadopago(payload, headers, data_id)
        return _normalize_mercadopago(_read_json(payload), headers)

    if provider == "flow":
        # Flow posts form-urlencoded data with a token; there is nothing to
        # verify locally, so the truth is fetched from the API.
        form = dict(urllib.parse.parse_qsl(payload.decode("utf-8", "replace")))
        return _normalize_flow(form)

    if provider == "stripe":
        _verify_stripe(payload, headers)
        return _normalize_generic(_read_json(payload))

    # Default: lemon squeezy
    _verify_lemon_squeezy(payload, headers)
    return _normalize_generic(_read_json(payload))


@login_not_required
@csrf_exempt
@require_POST
def billing_webhook(request):
    """Endpoint called by the payment provider."""
    provider = settings.BILLING_PROVIDER.lower()
    payload = request.body

    # El endpoint es publico (los proveedores no mandan token CSRF): se
    # limita por IP para que no sirva de inundador de logs ni de base de datos.
    rate_key = make_key("webhook", client_ip(request))
    if hit(rate_key, settings.WEBHOOK_RATE_WINDOW) > settings.WEBHOOK_RATE_LIMIT:
        logger.warning("Billing webhook rate limit exceeded.")
        return HttpResponse(status=429)

    try:
        normalized = _handle(
            provider, payload, request.headers, request.GET.get("data.id", "")
        )
    except SignatureError as exc:
        logger.warning("Rejected billing webhook: %s", exc)
        return HttpResponse(status=400)
    except ProviderMisconfigured as exc:
        logger.error("Billing webhook could not be processed: %s", exc)
        return JsonResponse({"status": "misconfigured"}, status=503)
    except Exception:  # noqa: BLE001 - never leak internals to the provider
        logger.exception("Unexpected error handling billing webhook")
        return HttpResponse(status=500)

    event = normalized["event"]
    email = (normalized["email"] or "").strip().lower()

    if not email:
        logger.warning("Billing webhook without a customer email: %s", event)
        return JsonResponse({"status": "ignored"}, status=200)

    workspace = Workspace.objects.filter(owner__email__iexact=email).first()
    if workspace is None:
        logger.warning("No workspace found for %s", email)
        return JsonResponse({"status": "unknown_customer"}, status=200)

    subscription, _ = SubscriptionStatus.objects.get_or_create(workspace=workspace)
    subscription.provider = provider
    if normalized.get("external_id"):
        subscription.external_id = normalized["external_id"]
    if normalized.get("period_end"):
        subscription.current_period_end = normalized["period_end"]

    if event in ACTIVATION_EVENTS:
        subscription.status = SubscriptionStatus.Status.ACTIVE
        workspace.plan = Workspace.Plan.PRO
        workspace.save(update_fields=["plan"])
    elif event in CANCELLATION_EVENTS:
        subscription.status = SubscriptionStatus.Status.CANCELLED
        workspace.plan = Workspace.Plan.FREE
        workspace.save(update_fields=["plan"])
    else:
        return JsonResponse({"status": "unhandled_event", "event": event}, status=200)

    subscription.save()
    logger.info("Billing event %s applied to workspace %s", event, workspace.pk)
    return JsonResponse({"status": "ok"})
