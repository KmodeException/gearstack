"""User and Workspace models.

GearStack is multi-tenant: every item belongs to a `Workspace`, and a
workspace belongs to exactly one owner. Users get a personal workspace
created automatically when they register.
"""

from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models


class UserManager(BaseUserManager):
    """Manager for a custom user model that authenticates with email."""

    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("El email es obligatorio.")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superusuario debe tener is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superusuario debe tener is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """User identified by email instead of username."""

    username = None
    email = models.EmailField(unique=True, verbose_name="Email")
    full_name = models.CharField(max_length=150, blank=True, verbose_name="Nombre completo")

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta:
        verbose_name = "Usuario"
        verbose_name_plural = "Usuarios"

    def __str__(self):
        return self.email

    @property
    def display_name(self):
        return self.full_name or self.email

    def get_active_workspace(self):
        """Return the workspace this user owns, creating one if needed."""
        workspace = self.workspaces.first()
        if workspace is None:
            workspace = Workspace.objects.create(
                owner=self,
                name=f"Espacio de {self.display_name}",
            )
        return workspace


class Workspace(models.Model):
    """Tenant boundary. Every inventory item is scoped to a workspace."""

    class Plan(models.TextChoices):
        FREE = "free", "Gratis"
        PRO = "pro", "Pro"

    name = models.CharField(max_length=120, verbose_name="Nombre")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="workspaces",
        verbose_name="Propietario",
    )
    plan = models.CharField(
        max_length=10, choices=Plan.choices, default=Plan.FREE, verbose_name="Plan"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Creado")

    class Meta:
        verbose_name = "Espacio de trabajo"
        verbose_name_plural = "Espacios de trabajo"
        ordering = ["-created_at"]

    def __str__(self):
        return self.name

    @property
    def is_pro(self):
        return self.plan == self.Plan.PRO

    @property
    def item_limit(self):
        """Maximum number of items allowed, or None when unlimited."""
        from django.conf import settings as django_settings

        if self.is_pro:
            return None
        return django_settings.FREE_PLAN_ITEM_LIMIT

    @property
    def items_count(self):
        return self.items.count()

    @property
    def limit_reached(self):
        limit = self.item_limit
        return limit is not None and self.items_count >= limit

    @property
    def items_remaining(self):
        limit = self.item_limit
        if limit is None:
            return None
        return max(limit - self.items_count, 0)
