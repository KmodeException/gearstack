"""Billing webhook handling.

The provider calls this endpoint after a successful payment (or a
cancellation). We verify the signature, then flip the workspace plan.

Supported out of the box: Lemon Squeezy (default) and Stripe. The signature
scheme differs, so the verification is delegated per provider.
"""

import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.models import Workspace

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
}

# Events that mean "the customer stopped paying".
CANCELLATION_EVENTS = {
    "subscription_cancelled",
    "subscription_expired",
    "subscription_paused",
    "checkout.session.expired",
    "invoice.payment_failed",
}


def _verify_lemon_squeezy(payload: bytes, headers) -> bool:
    """Lemon Squeezy signs with X-Signature: HMAC-SHA256 hex of the raw body."""
    secret = settings.BILLING_WEBHOOK_SECRET
    if not secret:
        logger.warning("BILLING_WEBHOOK_SECRET not set; cannot verify webhook.")
        return False

    signature = headers.get("X-Signature", "")
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, signature)


def _verify_stripe(payload: bytes, headers) -> bool:
    """Stripe signs with Stripe-Signature: t=<ts>,v1=<hmac>."""
    secret = settings.BILLING_WEBHOOK_SECRET
    if not secret:
        logger.warning("BILLING_WEBHOOK_SECRET not set; cannot verify webhook.")
        return False

    header = headers.get("Stripe-Signature", "")
    parts = dict(
        piece.split("=", 1) for piece in header.split(",") if "=" in piece
    )
    timestamp = parts.get("t")
    signature = parts.get("v1")
    if not timestamp or not signature:
        return False

    signed_payload = f"{timestamp}.".encode("utf-8") + payload
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, signature)


def _verify_signature(payload: bytes, headers) -> bool:
    provider = settings.BILLING_PROVIDER.lower()
    if provider == "stripe":
        return _verify_stripe(payload, headers)
    return _verify_lemon_squeezy(payload, headers)


def _extract_email(data: dict) -> str:
    """Pull the customer email out of the provider payload."""
    attributes = data.get("attributes", {}) or {}
    meta = data.get("meta", {}) or {}
    custom_data = meta.get("custom_data", {}) or {}

    email = (
        attributes.get("user_email")
        or attributes.get("email")
        or custom_data.get("email")
        or meta.get("user_email")
        or (data.get("data", {}) or {}).get("attributes", {}).get("email")
    )
    return (email or "").strip().lower()


def _extract_external_id(data: dict) -> str:
    attributes = data.get("attributes", {}) or {}
    return str(
        attributes.get("id")
        or attributes.get("subscription_id")
        or data.get("id")
        or ""
    )


def _extract_period_end(data: dict):
    attributes = data.get("attributes", {}) or {}
    raw = attributes.get("current_period_end") or attributes.get("ends_at")
    if not raw:
        return None
    from datetime import datetime, timezone as dt_timezone

    try:
        return datetime.fromtimestamp(int(raw), tz=dt_timezone.utc)
    except (TypeError, ValueError, OSError):
        return None


@login_not_required
@csrf_exempt
@require_POST
def billing_webhook(request):
    """Endpoint called by the payment provider."""
    payload = request.body

    if not _verify_signature(payload, request.headers):
        logger.warning("Rejected billing webhook with invalid signature.")
        return HttpResponse(status=400)

    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponse(status=400)

    event_name = (data.get("meta", {}) or {}).get("event_name") or data.get("type") or ""
    email = _extract_email(data)

    if not email:
        logger.warning("Billing webhook without a customer email: %s", event_name)
        return JsonResponse({"status": "ignored"}, status=200)

    workspace = Workspace.objects.filter(owner__email__iexact=email).first()
    if workspace is None:
        logger.warning("No workspace found for %s", email)
        return JsonResponse({"status": "unknown_customer"}, status=200)

    subscription, _ = SubscriptionStatus.objects.get_or_create(workspace=workspace)
    subscription.provider = settings.BILLING_PROVIDER
    subscription.external_id = _extract_external_id(data)

    period_end = _extract_period_end(data)
    if period_end:
        subscription.current_period_end = period_end

    if event_name in ACTIVATION_EVENTS:
        subscription.status = SubscriptionStatus.Status.ACTIVE
        workspace.plan = Workspace.Plan.PRO
        workspace.save(update_fields=["plan"])
    elif event_name in CANCELLATION_EVENTS:
        subscription.status = SubscriptionStatus.Status.CANCELLED
        workspace.plan = Workspace.Plan.FREE
        workspace.save(update_fields=["plan"])
    else:
        return JsonResponse({"status": "unhandled_event", "event": event_name}, status=200)

    subscription.save()
    logger.info("Billing event %s applied to workspace %s", event_name, workspace.pk)
    return JsonResponse({"status": "ok"})
