"""Upgrade / paywall views."""

import logging

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Workspace
from gearstack_core.throttling import hit, is_blocked, make_key

from .checkout import CheckoutError, create_checkout, provider_ready
from .models import SubscriptionStatus

logger = logging.getLogger(__name__)


def _safe_checkout_url(url: str) -> str:
    """Solo se acepta un checkout http(s).

    La URL viene de la configuracion, pero se renderiza como href: un
    "javascript:" accidental seria un XSS servido desde la propia app.
    """
    if url and url.lower().startswith(("https://", "http://")):
        return url
    return ""


def upgrade(request):
    """Show the paywall and the Pro plan details."""
    workspace = request.user.get_active_workspace()
    return render(request, "billing/upgrade.html", _upgrade_context(request, workspace))


def _upgrade_context(request, workspace, **extra) -> dict:
    """Datos de la pantalla de upgrade."""
    subscription = getattr(workspace, "subscription", None)
    checkout_url = _safe_checkout_url(settings.BILLING_CHECKOUT_URL)
    ready = provider_ready()
    context = {
        "workspace": workspace,
        "subscription": subscription,
        "checkout_url": checkout_url,
        # El checkout real de la pasarela tiene prioridad sobre la URL fija.
        "checkout_ready": ready,
        "checkout_configured": ready or bool(checkout_url),
        "price_label": settings.BILLING_PRO_PRICE_LABEL,
        "item_limit": workspace.item_limit,
        "items_remaining": workspace.items_remaining,
        "item_count": workspace.items_count,
        "provider": settings.BILLING_PROVIDER,
        # Boton de activacion manual: solo aparece si el flag esta activo.
        # En produccion es False y la unica via es el pago confirmado.
        "allow_manual_activation": settings.ALLOW_MANUAL_PRO_ACTIVATION,
    }
    context.update(extra)
    return context


@require_POST
def checkout(request):
    """Abre el checkout real en la pasarela y manda al usuario a pagar.

    El checkout se crea en el servidor: la referencia del comercio viaja al
    proveedor, asi que el webhook puede reconocer el pago aunque el
    pagador use un email distinto al de su cuenta.
    """
    workspace = request.user.get_active_workspace()

    # Abrir un checkout llama a la pasarela: sin limite, un usuario logeado
    # puede llenar la pasarela de pedidos de pago.
    key = make_key("checkout", workspace.pk)
    if is_blocked(key, settings.CHECKOUT_RATE_LIMIT):
        return render(
            request,
            "billing/upgrade.html",
            _upgrade_context(
                request,
                workspace,
                checkout_error="Demasiados intentos de pago seguidos. Espera un rato.",
            ),
        )
    hit(key, settings.CHECKOUT_RATE_WINDOW)

    try:
        result = create_checkout(
            workspace=workspace,
            user=request.user,
            request=request,
        )
    except CheckoutError as exc:
        logger.warning("Checkout no se pudo crear: %s", exc)
        return render(
            request,
            "billing/upgrade.html",
            _upgrade_context(request, workspace, checkout_error=str(exc)),
        )
    return redirect(result["url"])


@login_not_required
def pricing(request):
    """Public pricing section used by the landing page."""
    return render(
        request,
        "billing/pricing.html",
        {
            "price_label": settings.BILLING_PRO_PRICE_LABEL,
            "free_plan_limit": settings.FREE_PLAN_ITEM_LIMIT,
        },
    )


@require_POST
def activate_pro(request):
    """Mark a workspace as Pro. Useful for local/manual activation.

    In production this is handled exclusively by the billing webhook; this
    endpoint is disabled unless ALLOW_MANUAL_PRO_ACTIVATION is enabled.
    POST only: activar el plan no puede ser el efecto de un simple GET.
    """
    if not settings.ALLOW_MANUAL_PRO_ACTIVATION:
        # 404 y no 405: el endpoint no existe en produccion y no se announce
        # que metodo habria que usar.
        raise Http404("Este endpoint no esta disponible.")

    workspace = request.user.get_active_workspace()
    workspace.plan = Workspace.Plan.PRO
    workspace.save(update_fields=["plan"])
    SubscriptionStatus.objects.update_or_create(
        workspace=workspace,
        defaults={"status": SubscriptionStatus.Status.ACTIVE, "provider": "manual"},
    )

    from django.shortcuts import redirect

    return redirect("inventory:dashboard")
