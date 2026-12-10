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
from gearstack_core.mail import render_subject, send_gearstack_mail, site_base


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
                # Aviso al titular: que el plan se apago es informacion que
                # necesita, y es la ventana para que renueve. Se manda solo
                # en la transicion a past_due, asi que no se repite.
                self._avisar_baja(subscription)

            subscription.workspace.plan = Workspace.Plan.FREE
            subscription.workspace.save(update_fields=["plan"])
            bajadas += 1

        self.stdout.write(self.style.SUCCESS(f"{bajadas} suscripciones bajadas a free"))

    def _avisar_baja(self, subscription):
        """Manda el aviso de que el plan se apago."""
        workspace = subscription.workspace
        owner = workspace.owner
        domain, protocol = site_base()
        send_gearstack_mail(
            subject=render_subject("emails/subscription_expired_subject.txt"),
            to=owner.email,
            template="emails/subscription_expired.txt",
            template_html="emails/subscription_expired.html",
            context={
                "user": owner,
                "workspace": workspace,
                "subscription": subscription,
                "domain": domain,
                "protocol": protocol,
                "site_name": "GearStack",
            },
        )
