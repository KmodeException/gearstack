"""Subscription tracking.

The billing provider is the source of truth for payments; this table mirrors
that state so the app can gate features without calling out on every request.
"""

from django.db import models


class CheckoutSession(models.Model):
    """Checkout abierto en la pasarela.

    Guarda la referencia que el comercio manda al proveedor al abrir el
    checkout. Es lo que permite reconocer el pago en el webhook aunque el
    pagador use un email distinto al de la cuenta.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pendiente"
        PAID = "paid", "Pagado"
        CANCELLED = "cancelled", "Cancelado"
        FAILED = "failed", "Fallido"

    workspace = models.ForeignKey(
        "accounts.Workspace",
        on_delete=models.CASCADE,
        related_name="checkout_sessions",
        verbose_name="Espacio de trabajo",
    )
    provider = models.CharField(max_length=32, verbose_name="Proveedor")
    reference = models.CharField(
        max_length=100, blank=True, verbose_name="Referencia del comercio"
    )
    external_id = models.CharField(
        max_length=255, blank=True, verbose_name="ID del proveedor"
    )
    amount = models.IntegerField(default=0, verbose_name="Monto")
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        verbose_name="Estado",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Creado")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Actualizado")

    class Meta:
        verbose_name = "Checkout"
        verbose_name_plural = "Checkouts"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["reference"]),
            models.Index(fields=["external_id"]),
        ]

    def __str__(self):
        return f"{self.provider}:{self.reference or self.external_id}"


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
    # Fin del periodo pagado que ya se aviso. Guarda el periodo y no la
    # fecha del aviso: un aviso es por periodo, y con la fecha no se puede
    # distinguir "ya avise de este periodo" de "avise del anterior".
    expiry_notified_for = models.DateTimeField(
        null=True, blank=True, verbose_name="Periodo ya avisado"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Creado")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Actualizado")

    class Meta:
        verbose_name = "Suscripción"
        verbose_name_plural = "Suscripciones"

    def __str__(self):
        return f"{self.workspace} - {self.get_status_display()}"
