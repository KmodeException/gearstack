"""Baja a free las suscripciones cuyo periodo pagado ya termino.

Se corre periodicamente (cron) en el servidor. Hace dos cosas:

* las suscripciones canceladas cuyo periodo pagado ya vencio bajan a free;
* las suscripciones activas cuyo periodo vencio sin renovarse tambien, porque
  una notificacion perdida no puede dejar el Pro para siempre.
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import Workspace
from billing.models import SubscriptionStatus


class Command(BaseCommand):
    help = "Baja a free las suscripciones cuyo periodo pagado ya termino."

    def handle(self, *args, **options):
        now = timezone.now()
        vencidas = list(
            SubscriptionStatus.objects.filter(current_period_end__lt=now).select_related(
                "workspace"
            )
        )
        # Las que nunca tuvieran fin de periodo (creadas antes de existiera
        # este control) se vencen por antiguedad, no se quedan para siempre.
        vencidas += list(
            SubscriptionStatus.objects.filter(
                current_period_end__isnull=True,
                status=SubscriptionStatus.Status.ACTIVE,
                created_at__lt=now - timedelta(days=settings.BILLING_PRO_PERIOD_DAYS),
            ).select_related("workspace")
        )

        bajadas = 0
        for subscription in vencidas:
            if subscription.status not in (
                SubscriptionStatus.Status.ACTIVE,
                SubscriptionStatus.Status.CANCELLED,
            ):
                continue

            if subscription.status == SubscriptionStatus.Status.ACTIVE:
                # El periodo se termino y no hay renovacion: quedo sin pago.
                subscription.status = SubscriptionStatus.Status.PAST_DUE
                subscription.save(update_fields=["status", "updated_at"])

            subscription.workspace.plan = Workspace.Plan.FREE
            subscription.workspace.save(update_fields=["plan"])
            bajadas += 1

        self.stdout.write(self.style.SUCCESS(f"{bajadas} suscripciones bajadas a free"))
