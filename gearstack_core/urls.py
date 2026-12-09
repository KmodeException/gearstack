"""Root URL configuration."""

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import render
from django.urls import include, path


@login_not_required
def landing(request):
    """Public landing page."""
    return render(
        request,
        "landing.html",
        {
            "price_label": settings.BILLING_PRO_PRICE_LABEL,
            "free_plan_limit": settings.FREE_PLAN_ITEM_LIMIT,
        },
    )


@login_not_required
def health(request):
    """Lightweight health check used by the VPS / container orchestrator."""
    return render(request, "health.html", {"status": "ok"})


urlpatterns = [
    path("", landing, name="landing"),
    path("health/", health, name="health"),
    path("accounts/", include("accounts.urls")),
    path("billing/", include("billing.urls")),
    path("", include("inventory.urls")),
    path("admin/", admin.site.urls),
]
