"""Root URL configuration."""

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import redirect, render
from django.urls import include, path


def _landing_context():
    return {
        "price_label": settings.BILLING_PRO_PRICE_LABEL,
        "free_plan_limit": settings.FREE_PLAN_ITEM_LIMIT,
    }


@login_not_required
def home(request):
    """Entry point: marketing page for visitors, dashboard for members."""
    if request.user.is_authenticated:
        return redirect("inventory:dashboard")
    return render(request, "landing.html", _landing_context())


@login_not_required
def landing(request):
    """Public landing page (always the marketing page)."""
    return render(request, "landing.html", _landing_context())


@login_not_required
def health(request):
    """Lightweight health check used by the VPS / container orchestrator."""
    return render(request, "health.html", {"status": "ok"})


@login_not_required
def privacidad(request):
    """Politica de privacidad (Ley 19.628)."""
    return render(request, "legal/privacidad.html")


@login_not_required
def terminos(request):
    """Terminos del servicio."""
    return render(request, "legal/terminos.html")


urlpatterns = [
    path("", home, name="home"),
    path("landing/", landing, name="landing"),
    path("health/", health, name="health"),
    path("legal/privacidad/", privacidad, name="privacidad"),
    path("legal/terminos/", terminos, name="terminos"),
    path("accounts/", include("accounts.urls")),
    path("billing/", include("billing.urls")),
    path("inventario/", include("inventory.urls")),
    path("admin/", admin.site.urls),
]
