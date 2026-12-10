"""Apertura real del checkout en la pasarela.

Cada proveedor abre el pago de forma distinta:

* **Flow**: POST /payment/create devuelve la url y el token del pago. El
  'commerceOrder' es la orden del comercio: la usamos como referencia para
  saber a que workspace pertenece el pago, aunque se pague con otro email.
* **Mercado Pago**: POST /checkout/preferences devuelve el 'init_point' (la
  pagina de pago) y acepta 'external_reference' y 'metadata'.

En los dos casos se manda nuestra referencia al proveedor y se guarda un
CheckoutSession, que es lo que despues usa el webhook para encontrar el
workspace del pago.
"""

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4

from django.conf import settings
from django.urls import reverse

from .models import CheckoutSession
from .webhooks import flow_signature

logger = logging.getLogger(__name__)

# Dominios en los que la pasarela puede devolver la url de pago. Sin esta
# lista, una respuesta manipulada podria mandar al usuario a una pagina de
# phishing con el mismo aspecto que la pasarela.
FLOW_HOSTS = ("flow.cl",)
MP_HOSTS = (
    "mercadopago.com",
    "mercadopago.com.ar",
    "mercadopago.com.br",
    "mercadopago.com.mx",
    "mercadopago.com.cl",
    "mercadopago.com.co",
    "mercadopago.com.pe",
    "mercadopago.com.uy",
)


class CheckoutError(Exception):
    """El checkout no se pudo abrir."""


def _host_allowed(url: str, provider: str) -> bool:
    """True si la url es https y su host pertenece al proveedor."""
    if not url.lower().startswith("https://"):
        return False
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    allowed = FLOW_HOSTS if provider == "flow" else MP_HOSTS
    return any(host == domain or host.endswith("." + domain) for domain in allowed)


def _safe_provider_url(url: str, provider: str) -> str:
    """Valida la url de pago que devuelve la pasarela.

    Esa url se usa como redireccion: si la respuesta del proveedor estuviera
    manipulada, el usuario caeria en una pagina de phishing con el mismo
    aspecto que la pasarela.
    """
    if not _host_allowed(url, provider):
        raise CheckoutError(f"la pasarela devolvio una url no confiable: {url}")
    return url


def _reference(workspace) -> str:
    """Referencia unica del checkout que viaja al proveedor."""
    return f"gs-{workspace.pk}-{uuid4().hex[:12]}"


def _base_url(request) -> str:
    """Base del sitio para armar las urls absolutas.

    Se usa SITE_URL cuando esta configurada: con ALLOWED_HOSTS='*' la
    cabecera Host la manda el cliente, y la url de notificacion podria ir a
    un host ajeno (y con ella el token de Flow).
    """
    configured = getattr(settings, "SITE_URL", "")
    if configured:
        return configured.rstrip("/")
    return request.build_absolute_uri("/").rstrip("/")


def _notify_url(request) -> str:
    """A donde el proveedor avisa que el pago quedo listo."""
    return f"{_base_url(request)}{reverse('billing:webhook')}"


def _success_url(request) -> str:
    """A donde vuelve el usuario despues de pagar."""
    configured = getattr(settings, "BILLING_SUCCESS_URL", "")
    if configured:
        return configured
    return f"{_base_url(request)}{reverse('billing:upgrade')}"


def _post_form(url: str, params: dict) -> dict:
    """POST form-urlencoded (lo que espera Flow)."""
    data = urllib.parse.urlencode(params).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise CheckoutError(f"la pasarela rechazo el checkout: {exc.code} {detail}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise CheckoutError(f"no se pudo crear el checkout: {exc}") from exc


def _post_json(url: str, payload: dict, token: str = "") -> dict:
    """POST JSON (lo que espera Mercado Pago)."""
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise CheckoutError(f"la pasarela rechazo el checkout: {exc.code} {detail}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise CheckoutError(f"no se pudo crear el checkout: {exc}") from exc


def _create_flow_checkout(*, workspace, user, request, amount, currency, subject) -> dict:
    """Abre un pago en Flow con POST /payment/create."""
    api_key = settings.BILLING_FLOW_API_KEY
    secret_key = settings.BILLING_FLOW_SECRET_KEY
    if not api_key or not secret_key:
        raise CheckoutError(
            "faltan las credenciales de Flow "
            "(BILLING_FLOW_API_KEY / BILLING_FLOW_SECRET_KEY)"
        )

    reference = _reference(workspace)
    params = {
        "apiKey": api_key,
        "amount": str(amount),
        "currency": currency,
        "subject": subject,
        "email": user.email,
        # Referencia del comercio: con ella el webhook reconoce el pago
        # aunque el pagador use otro email.
        "commerceOrder": reference,
        "urlConfirmation": _notify_url(request),
        "urlReturn": _success_url(request),
    }
    # La firma va sobre los parametros sin la propia firma.
    params["s"] = flow_signature(params, secret_key)

    base = settings.BILLING_FLOW_API_URL.rstrip("/")
    response = _post_form(f"{base}/payment/create", params)

    token = str(response.get("token", ""))
    url = str(response.get("url", ""))
    if not token or not url:
        logger.warning("Respuesta inesperada de Flow: %s", response)
        raise CheckoutError("Flow no devolvio los datos del checkout")
    url = _safe_provider_url(url, "flow")

    session = CheckoutSession.objects.create(
        workspace=workspace,
        provider="flow",
        reference=reference,
        external_id=token,
        amount=amount,
    )
    # Flow manda al pagador a la url con el token como parametro.
    return {
        "url": f"{url}?token={urllib.parse.quote(token)}",
        "reference": reference,
        "external_id": token,
        "session": session,
    }


def _create_mp_checkout(*, workspace, user, request, amount, currency, subject) -> dict:
    """Abre un pago en Mercado Pago con POST /checkout/preferences."""
    access_token = settings.BILLING_MP_ACCESS_TOKEN
    if not access_token:
        raise CheckoutError("falta BILLING_MP_ACCESS_TOKEN")

    reference = _reference(workspace)
    payload = {
        "items": [{"title": subject, "quantity": 1, "unit_price": amount}],
        "external_reference": reference,
        "metadata": {"workspace_id": str(workspace.pk)},
        "notification_url": _notify_url(request),
        "back_urls": {
            "success": _success_url(request),
            "pending": _success_url(request),
            "failure": _success_url(request),
        },
        "auto_return": "approved",
    }
    response = _post_json(
        "https://api.mercadopago.com/checkout/preferences", payload, access_token
    )

    init_point = str(response.get("init_point") or response.get("sandbox_init_point") or "")
    preference_id = str(response.get("id", ""))
    if not init_point:
        logger.warning("Respuesta inesperada de Mercado Pago: %s", response)
        raise CheckoutError("Mercado Pago no devolvio los datos del checkout")
    init_point = _safe_provider_url(init_point, "mercadopago")

    session = CheckoutSession.objects.create(
        workspace=workspace,
        provider="mercadopago",
        reference=reference,
        external_id=preference_id,
        amount=amount,
    )
    return {
        "url": init_point,
        "reference": reference,
        "external_id": preference_id,
        "session": session,
    }


def create_checkout(*, workspace, user, request, amount=None, currency=None, subject=None) -> dict:
    """Abre el checkout en la pasarela configurada.

    Devuelve la url a la que hay que mandar al pagador, la referencia del
    checkout y el CheckoutSession guardado.
    """
    provider = settings.BILLING_PROVIDER.lower()
    amount = settings.BILLING_PRO_PRICE_AMOUNT if amount is None else amount
    currency = settings.BILLING_CURRENCY if currency is None else currency
    subject = subject or f"Plan Pro {settings.BILLING_PRO_PRICE_LABEL}"

    if provider == "flow":
        return _create_flow_checkout(
            workspace=workspace,
            user=user,
            request=request,
            amount=amount,
            currency=currency,
            subject=subject,
        )
    if provider == "mercadopago":
        return _create_mp_checkout(
            workspace=workspace,
            user=user,
            request=request,
            amount=amount,
            currency=currency,
            subject=subject,
        )
    raise CheckoutError(f"el proveedor '{provider}' no abre checkouts desde la app")


def provider_ready() -> bool:
    """True si el proveedor configurado tiene credenciales para cobrar."""
    provider = settings.BILLING_PROVIDER.lower()
    if provider == "flow":
        return bool(settings.BILLING_FLOW_API_KEY and settings.BILLING_FLOW_SECRET_KEY)
    if provider == "mercadopago":
        return bool(settings.BILLING_MP_ACCESS_TOKEN)
    return False
