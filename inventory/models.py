"""Inventory domain models.

All records are scoped to a `Workspace`, which is the tenant boundary.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone


class Category(models.Model):
    """A colour-coded grouping of items inside a workspace."""

    workspace = models.ForeignKey(
        "accounts.Workspace",
        on_delete=models.CASCADE,
        related_name="categories",
        verbose_name="Espacio de trabajo",
    )
    name = models.CharField(max_length=100, verbose_name="Nombre")
    color_hex = models.CharField(
        max_length=7, default="#6366f1", verbose_name="Color"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Creado")

    class Meta:
        verbose_name = "Categoría"
        verbose_name_plural = "Categorías"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "name"], name="unique_category_per_workspace"
            )
        ]

    def __str__(self):
        return self.name


class Item(models.Model):
    """A tool, piece of equipment or stock unit tracked by the workspace."""

    class Status(models.TextChoices):
        AVAILABLE = "available", "Disponible"
        IN_USE = "in_use", "En uso"
        MAINTENANCE = "maintenance", "Mantenimiento"
        LOST = "lost", "Perdido"

    workspace = models.ForeignKey(
        "accounts.Workspace",
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="Espacio de trabajo",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="items",
        verbose_name="Categoría",
    )
    name = models.CharField(max_length=200, verbose_name="Nombre")
    sku_or_serial = models.CharField(
        max_length=100, blank=True, verbose_name="SKU / Nº de serie"
    )
    quantity = models.PositiveIntegerField(default=1, verbose_name="Cantidad")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.AVAILABLE,
        verbose_name="Estado",
    )
    assigned_to = models.CharField(
        max_length=150, blank=True, verbose_name="Asignado a"
    )
    notes = models.TextField(blank=True, verbose_name="Notas")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Creado")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Actualizado")

    class Meta:
        verbose_name = "Ítem"
        verbose_name_plural = "Ítems"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["workspace", "name"]),
            models.Index(fields=["workspace", "status"]),
        ]

    def __str__(self):
        return self.name

    @property
    def status_label(self):
        return self.get_status_display()

    @property
    def status_color(self):
        return {
            self.Status.AVAILABLE: "emerald",
            self.Status.IN_USE: "amber",
            self.Status.MAINTENANCE: "sky",
            self.Status.LOST: "rose",
        }.get(self.status, "slate")

    @property
    def status_badge_class(self):
        """Clases completas de la insignia de estado.

        Se devuelven enteras y no se componen en la plantilla ("bg-{{ color
        }}-100"): el CDN de Tailwind las inventa en runtime, pero un Tailwind
        compilado con purgado de clases las ignoraria y la insignia saldría
        sin estilo.
        """
        return {
            self.Status.AVAILABLE: "bg-emerald-100 text-emerald-800 ring-1 ring-inset ring-emerald-200",
            self.Status.IN_USE: "bg-amber-100 text-amber-800 ring-1 ring-inset ring-amber-200",
            self.Status.MAINTENANCE: "bg-sky-100 text-sky-800 ring-1 ring-inset ring-sky-200",
            self.Status.LOST: "bg-rose-100 text-rose-800 ring-1 ring-inset ring-rose-200",
        }.get(self.status, "bg-slate-100 text-slate-700 ring-1 ring-inset ring-slate-200")


class MovementLog(models.Model):
    """Audit trail of quantity and status changes on an item."""

    class Action(models.TextChoices):
        CREATED = "created", "Creado"
        UPDATED = "updated", "Actualizado"
        QUANTITY_CHANGED = "quantity_changed", "Cantidad modificada"
        STATUS_CHANGED = "status_changed", "Estado modificado"
        DELETED = "deleted", "Eliminado"

    item = models.ForeignKey(
        Item,
        on_delete=models.CASCADE,
        related_name="movements",
        verbose_name="Ítem",
    )
    action = models.CharField(
        max_length=30, choices=Action.choices, verbose_name="Acción"
    )
    previous_qty = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="Cantidad anterior"
    )
    new_qty = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="Cantidad nueva"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="movements",
        verbose_name="Usuario",
    )
    timestamp = models.DateTimeField(default=timezone.now, verbose_name="Fecha")

    class Meta:
        verbose_name = "Movimiento"
        verbose_name_plural = "Movimientos"
        ordering = ["-timestamp"]

    def __str__(self):
        return f"{self.get_action_display()} - {self.item}"
