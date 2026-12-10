"""Billing webhook handling.

Each payment gateway signs or authenticates its notifications differently, so
this module keeps one adapter per provider and normalises the result to a
common shape:

    {"event": str, "email": str, "external_id": str, "reference": str,
     "period_end": datetime}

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
from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse, JsonResponse
from django.utils import timezone as django_timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.models import Workspace
from gearstack_core.throttling import client_ip, hit, make_key

from .models import CheckoutSession, SubscriptionStatus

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
    # Flow y Mercado Pago, con el estado leido de la API del proveedor.
    "subscription.paid",
    "subscription.authorized",
    "payment.paid",
    "payment.succeeded",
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
    # Flow y Mercado Pago, con el estado leido de la API del proveedor.
    "subscription.cancelled",
    "subscription.expired",
    "subscription.rejected",
    "subscription.refunded",
    "payment.rejected",
    "payment.failed",
    "payment.reversed",
}

# Events that mean "the payment is still in the air". No cambian el plan:
# el proveedor sigue esperando (o el banco todavia no confirma).
PENDING_EVENTS = {
    "subscription.pending",
    "payment.pending",
    "payment.in_process",
}

# -----------------------------------------------------------------------
# Estados que devuelve cada proveedor
# -----------------------------------------------------------------------
# Flow: GET /payment/getStatus -> PaymentStatus. El campo 'status' es un
# ENTERO (ver developers.flow.cl/api): 1 pendiente, 2 pagado, 3 rechazado,
# 4 cancelado. GET /subscription/get -> Subscription, donde 'status' es
# 1 activa / 0 inactiva.
FLOW_PAYMENT_STATUS = {
    1: "subscription.pending",
    2: "subscription.paid",
    3: "subscription.rejected",
    4: "subscription.cancelled",
}
FLOW_SUBSCRIPTION_STATUS = {
    0: "subscription.cancelled",
    1: "subscription.paid",
}

# Mercado Pago: estado del pago (GET /v1/payments/{id}) y de la
# suscripcion (GET /preapproval/{id}).
MP_PAYMENT_STATUS = {
    "approved": "payment.approved",
    "authorized": "payment.pending",
    "in_process": "payment.pending",
    "pending_review": "payment.pending",
    "rejected": "payment.rejected",
    "cancelled": "payment.cancelled",
    "charged_back": "payment.reversed",
    "refunded": "payment.reversed",
}
MP_SUBSCRIPTION_STATUS = {
    "authorized": "subscription.activated",
    "pending": "subscription.pending",
    "paused": "subscription.paused",
    "cancelled": "subscription.cancelled",
    "expired": "subscription.expired",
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
    payer = data.get("payer")
    customer = data.get("customer")
    # 'payer' puede venir como objeto o como el email en texto.
    payer_email = payer.get("email") if isinstance(payer, dict) else payer
    customer_email = customer.get("email") if isinstance(customer, dict) else customer

    email = _first(
        attributes.get("user_email"),
        attributes.get("email"),
        custom_data.get("email"),
        meta.get("user_email"),
        inner.get("email"),
        payer_email,
        customer_email,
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
        data.get("next_payment_date"),
        data.get("period_end"),
    )
    if not raw:
        return None
    text = str(raw).strip()
    try:
        value = int(text)
    except ValueError:
        # Mercado Pago manda fechas ISO en algunos campos.
        return _parse_iso_datetime(text)
    # Mercado Pago manda milisegundos en algunos campos.
    if value > 100_000_000_000:
        value //= 1000
    try:
        return datetime.fromtimestamp(value, tz=dt_timezone.utc)
    except (OSError, OverflowError, ValueError):
        return None


def _parse_iso_datetime(text: str):
    """Fecha ISO (con o sin zona horaria) convertida a datetime."""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return django_timezone.make_aware(parsed)
    return parsed


def _extract_reference(data: dict) -> str:
    """Referencia del comercio que viaja dentro del payload."""
    attributes = data.get("attributes") or {}
    meta = data.get("meta") or {}
    custom_data = meta.get("custom_data") or {}
    inner = (data.get("data") or {}).get("attributes") or {}
    return str(
        _first(
            attributes.get("reference"),
            custom_data.get("reference"),
            inner.get("reference"),
            data.get("external_reference"),
            data.get("commerceOrder"),
        )
        or ""
    )


def _event_name(data: dict) -> str:
    """Nombre del evento dentro de una notificacion.

    El 'action' va antes que el 'type' porque en Mercado Pago el 'type' es
    el TOPICO (payment, subscription, ...) y el 'action' es lo que paso de
    verdad (payment.approved, payment.rejected, ...). Sin esa distincion
    un pago rechazado activaba el plan igual que uno aprobado.
    """
    meta = data.get("meta") or {}
    return str(
        _first(
            meta.get("event_name"),
            data.get("action"),
            data.get("type"),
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


def _mercadopago_get_authorized_payment(payment_id: str) -> dict:
    """Cobro recurrente de una suscripcion (GET /authorized_payments/{id})."""
    access_token = getattr(settings, "BILLING_MP_ACCESS_TOKEN", "")
    if not access_token:
        raise ProviderMisconfigured("BILLING_MP_ACCESS_TOKEN not configured")

    url = f"https://api.mercadopago.com/authorized_payments/{urllib.parse.quote(payment_id)}"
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
        raise ProviderMisconfigured(f"mercadopago authorized payment lookup failed: {exc}") from exc


def _mercadopago_get_subscription(subscription_id: str) -> dict:
    """Estado de una suscripcion de Mercado Pago (GET /preapproval/{id})."""
    access_token = getattr(settings, "BILLING_MP_ACCESS_TOKEN", "")
    if not access_token:
        raise ProviderMisconfigured("BILLING_MP_ACCESS_TOKEN not configured")

    url = f"https://api.mercadopago.com/preapproval/{urllib.parse.quote(subscription_id)}"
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
        raise ProviderMisconfigured(f"mercadopago subscription lookup failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Provider adapters
# ---------------------------------------------------------------------------
def _normalize_flow(form: dict) -> dict:
    """Normaliza la notificacion de Flow.

    Flow NO firma el webhook: manda un POST form-urlencoded con un 'token' y
    la verdad hay que pedirla a la API. GET /payment/getStatus devuelve el
    objeto PaymentStatus, donde:
      * 'status' es un ENTERO (1 pendiente, 2 pagado, 3 rechazado, 4 cancelado)
      * 'payer' es el email del pagador como STRING (no como objeto)
      * 'commerceOrder' es la orden del comercio: nuestra referencia

    Ver developers.flow.cl/api -> GET /payment/getStatus (PaymentStatus).
    """
    token = form.get("token", "")
    status = _flow_get_status(token)
    return {
        "event": _flow_event(status),
        "email": _flow_email(status),
        "external_id": token,
        "amount": _as_amount(status.get("amount")),
        "reference": str(
            _first(
                status.get("commerceOrder"),
                status.get("external_subscription_id"),
            )
            or ""
        ),
        "period_end": _flow_period_end(status),
    }


def _as_int(value) -> int:
    """Entero del estado que devuelve el proveedor (-1 si no se puede leer)."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return -1


def _as_amount(value) -> int:
    """Monto cobrado (0 si el proveedor no lo informa)."""
    try:
        return max(0, int(float(str(value).strip())))
    except (TypeError, ValueError):
        return 0


def _flow_event(status: dict) -> str:
    """Traduce el estado de la API de Flow a un evento interno."""
    value = _as_int(status.get("status"))
    if "subscriptionId" in status or "planId" in status:
        # Subscription: 1 activa, 0 inactiva.
        return FLOW_SUBSCRIPTION_STATUS.get(value, "subscription.pending")
    return FLOW_PAYMENT_STATUS.get(value, "subscription.pending")


def _flow_email(status: dict) -> str:
    """Flow manda 'payer' como el email del pagador (string, no objeto)."""
    payer = status.get("payer")
    if isinstance(payer, dict):
        email = payer.get("email")
    else:
        email = payer
    return str(email or "").strip().lower()


def _flow_period_end(status: dict):
    """Fin del periodo pagado, con el formato de Flow (yyyy-mm-dd hh:mm:ss)."""
    raw = _first(
        status.get("period_end"),
        status.get("subscription_end"),
        status.get("next_invoice_date"),
    )
    if not raw:
        return None
    text = str(raw).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            naive = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return django_timezone.make_aware(naive)
    return None


def _normalize_mercadopago(data: dict, headers, data_id: str = "") -> dict:
    """Normaliza la notificacion de Mercado Pago.

    La notificacion solo trae el topico ('type') y el evento ('action'); el
    resultado real del pago esta en la API, asi que se consulta ahi. La API
    es ademas la unica fuente de la referencia del comercio
    ('external_reference'), que es lo que permite saber a que workspace
    pertenece el pago.
    """
    inner = data.get("data") or {}
    body_id = str(inner.get("id") or "")
    # La firma de Mercado Pago cubre el 'id' del manifiesto, que llega en el
    # query string. El 'data.id' del CUERPO no va firmado: si se usara el,
    # un atacante que capture una notificacion podria apuntar la consulta a
    # otro pago y que el plan se activara por ese.
    if body_id and data_id and body_id != data_id:
        raise SignatureError("data.id no coincide con el id firmado")
    resource_id = data_id or body_id
    topic = str(data.get("type") or "").strip().lower()

    resource, status_map = _mercadopago_resource(topic, resource_id)
    state = _mp_state(resource)
    event = status_map.get(state, "")
    if not event:
        # Estado desconocido: NUNCA se activa por el nombre del evento, porque
        # el 'action' del cuerpo no va firmado. Se trata como pendiente.
        event = "payment.pending"

    payer = resource.get("payer") or {}
    nested = resource.get("payment") or {}
    metadata = resource.get("metadata") or {}
    # El email sale de la API, no del cuerpo de la notificacion.
    email = _first(
        payer.get("email"),
        nested.get("payer_email"),
        resource.get("email"),
    )
    reference = str(_first(resource.get("external_reference")) or "")
    workspace_pk = metadata.get("workspace_id")

    return {
        "event": event,
        "email": str(email or "").strip().lower(),
        "external_id": resource_id,
        "reference": reference,
        "workspace_pk": _as_pk(workspace_pk),
        "amount": _as_amount(
            _first(
                resource.get("transaction_amount"),
                nested.get("transaction_amount"),
                resource.get("amount"),
            )
        ),
        "period_end": _extract_period_end(resource),
    }


def _mp_state(resource: dict) -> str:
    """Estado real del pago segun Mercado Pago.

    En /authorized_payments/{id} la respuesta es tipo factura: el estado de
    arriba es 'scheduled' y el real viene anidado en 'payment.status'.
    """
    nested = resource.get("payment") or {}
    for value in (
        nested.get("status"),
        resource.get("status"),
        resource.get("summarized"),
    ):
        if value:
            return str(value).strip().lower()
    return ""


def _as_pk(value) -> int:
    """Id de workspace informado por el proveedor (0 si no viene)."""
    try:
        return max(0, int(str(value).strip()))
    except (TypeError, ValueError):
        return 0


def _mercadopago_resource(topic: str, resource_id: str):
    """Trae el recurso notificado y el mapa de estados que le corresponde."""
    if not resource_id:
        raise ProviderMisconfigured("notificacion sin data.id")

    if topic in ("subscription", "subscription_preapproval"):
        return _mercadopago_get_subscription(resource_id), MP_SUBSCRIPTION_STATUS
    if topic == "subscription_authorized_payment":
        # Cobro recurrente de una suscripcion: el id es el del pago.
        return _mercadopago_get_authorized_payment(resource_id), MP_PAYMENT_STATUS
    return _mercadopago_get_payment(resource_id), MP_PAYMENT_STATUS


def _normalize_generic(data: dict) -> dict:
    return {
        "event": _event_name(data),
        "email": _extract_email(data),
        "external_id": _extract_external_id(data),
        "reference": _extract_reference(data),
        "amount": _as_amount(
            _first((data.get("attributes") or {}).get("amount"), data.get("amount"))
        ),
        "period_end": _extract_period_end(data),
    }


def _handle(provider: str, payload: bytes, headers, data_id: str = "") -> dict:
    """Authenticate the notification and return the normalised payment data."""
    if provider == "mercadopago":
        # Mercado Pago sends data.id as a query parameter.
        _verify_mercadopago(payload, headers, data_id)
        return _normalize_mercadopago(_read_json(payload), headers, data_id)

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
    email = (normalized.get("email") or "").strip().lower()
    reference = (normalized.get("reference") or "").strip()

    workspace, session = _resolve_workspace(
        provider=provider,
        reference=reference,
        email=email,
        external_id=normalized.get("external_id") or "",
        workspace_pk=normalized.get("workspace_pk") or 0,
    )
    if workspace is None:
        logger.warning(
            "No workspace found for reference=%s email=%s event=%s",
            reference or "-",
            email or "-",
            event,
        )
        return JsonResponse({"status": "unknown_customer"}, status=200)

    subscription, _ = SubscriptionStatus.objects.get_or_create(workspace=workspace)
    subscription.provider = provider
    if normalized.get("external_id"):
        subscription.external_id = normalized["external_id"]
    if normalized.get("period_end"):
        subscription.current_period_end = normalized["period_end"]

    if event in ACTIVATION_EVENTS:
        # Si el checkout sabe cuanto debia pagarse, el monto cobrado tiene que
        # coincidir: si no, un pago de 1 peso no puede abrir un plan de 9990.
        esperado = session.amount if session else 0
        cobrado = normalized.get("amount") or 0
        if esperado and cobrado and cobrado != esperado:
            logger.warning(
                "Checkout %s: se cobró %s y se esperaba %s",
                reference or "-",
                cobrado,
                esperado,
            )
            return JsonResponse({"status": "amount_mismatch"}, status=200)

        subscription.status = SubscriptionStatus.Status.ACTIVE
        if not subscription.current_period_end:
            # Si el proveedor no dice hasta cuando vale el pago, se asume el
            # ciclo del plan. Sin esto, un unico pago dejaria el Pro para
            # siempre: el comando expire_subscriptions no podria vencerlo.
            subscription.current_period_end = django_timezone.now() + timedelta(
                days=settings.BILLING_PRO_PERIOD_DAYS
            )
        workspace.plan = Workspace.Plan.PRO
        workspace.save(update_fields=["plan"])
        _mark_checkout_paid(reference)
    elif event in CANCELLATION_EVENTS:
        subscription.status = SubscriptionStatus.Status.CANCELLED
        # Si el cliente ya pago un periodo que todavia no termina, el Pro se
        # mantiene hasta su fin: el comando expire_subscriptions lo baja
        # despues. Bajar el plan al cancelar cobrando de mas al cliente.
        if not _paid_period_alive(subscription):
            workspace.plan = Workspace.Plan.FREE
            workspace.save(update_fields=["plan"])
        _mark_checkout(reference, CheckoutSession.Status.CANCELLED)
    elif event in PENDING_EVENTS:
        return JsonResponse({"status": "pending", "event": event}, status=200)
    else:
        return JsonResponse({"status": "unhandled_event", "event": event}, status=200)

    subscription.save()
    logger.info("Billing event %s applied to workspace %s", event, workspace.pk)
    return JsonResponse({"status": "ok"})


def _resolve_workspace(*, provider: str, reference: str, email: str, external_id: str, workspace_pk: int = 0):
    """Busca el workspace al que pertenece este pago.

    Primero por la referencia del checkout (la que mandamos al proveedor),
    despues por el id externo del checkout y, al final, por el email del
    pagador. El email es el ultimo recurso porque el pagador puede usar uno
    distinto al de su cuenta: en ese caso el cobro queda acreditado y el
    plan NO se activa en silencio.

    Devuelve el workspace y el checkout encontrado (o None).
    """
    if reference:
        session = (
            CheckoutSession.objects.filter(reference=reference)
            .select_related("workspace")
            .first()
        )
        if session:
            return session.workspace, session
    if workspace_pk:
        # Solo Mercado Pago lo manda, y lo manda en 'metadata', que viene de
        # la API: es un valor nuestro, no uno que elija el pagador.
        workspace = Workspace.objects.filter(pk=workspace_pk).first()
        if workspace:
            return workspace, None
    if external_id:
        session = (
            CheckoutSession.objects.filter(external_id=external_id)
            .select_related("workspace")
            .first()
        )
        if session:
            return session.workspace, session
    if email:
        workspace = Workspace.objects.filter(owner__email__iexact=email).first()
        if workspace:
            return workspace, None
    return None, None


def _paid_period_alive(subscription) -> bool:
    """True si el cliente ya pago un periodo que todavia no termina."""
    end = subscription.current_period_end
    return bool(end and end > django_timezone.now())


def _mark_checkout(reference: str, status: str) -> None:
    """Actualiza el checkout que originó el pago."""
    if not reference:
        return
    CheckoutSession.objects.filter(reference=reference).update(status=status)


def _mark_checkout_paid(reference: str) -> None:
    _mark_checkout(reference, CheckoutSession.Status.PAID)
