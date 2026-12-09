"""Subscription tracking.

The billing provider is the source of truth for payments; this table mirrors
that state so the app can gate features without calling out on every request.
"""

from django.db import models


class SubscriptionStatus(models.Model):
    """Current subscription state of a workspace."""

    class Status(models.TextChoices):
        FREE = "free", "Gratis"
        ACTIVE = "active", "Activo"
        CANCELLED = "cancelled", "Cancelado"
        PAST_DUE = "past_due", "Pago pendiente"

    workspace = models.OneToOneField(
        "accounts.Workspace",
        on_delete=models.CASCADE,
        related_name="subscription",
        verbose_name="Espacio de trabajo",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.FREE,
        verbose_name="Estado",
    )
    provider = models.CharField(max_length=50, blank=True, verbose_name="Proveedor")
    external_id = models.CharField(max_length=255, blank=True, verbose_name="ID externo")
    current_period_end = models.DateTimeField(
        null=True, blank=True, verbose_name="Fin del período"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Creado")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Actualizado")

    class Meta:
        verbose_name = "Suscripción"
        verbose_name_plural = "Suscripciones"

    def __str__(self):
        return f"{self.workspace} - {self.get_status_display()}"
