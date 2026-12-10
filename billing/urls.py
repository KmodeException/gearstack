from django.urls import path

from . import views, webhooks

app_name = "billing"

urlpatterns = [
    path("upgrade/", views.upgrade, name="upgrade"),
    path("checkout/", views.checkout, name="checkout"),
    path("pricing/", views.pricing, name="pricing"),
    path("activate-pro/", views.activate_pro, name="activate_pro"),
    path("webhook/", webhooks.billing_webhook, name="webhook"),
]
