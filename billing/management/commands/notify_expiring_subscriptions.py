"""Avisa por correo de los planes Pro que estan por vencer.

El cobro es de un periodo (30 dias) y la renovacion no es automatica: sin
este aviso, el cliente se queda sin Pro un dia sin enterarse. Es la
ventana para renovar, y ademas evita el reclamo de "la app se apago sola".

Se corre junto con expire_subscriptions (cron diario).
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from billing.models import SubscriptionStatus
from gearstack_core.mail import render_subject, send_gearstack_mail, site_base


class Command(BaseCommand):
    help = "Avisa por correo de los planes Pro por vencer."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=7,
            help="Dias de anticipacion del aviso (por defecto 7).",
        )

    def handle(self, *args, **options):
        dias = options["days"]
        ahora = timezone.now()
        horizonte = ahora + timedelta(days=dias)

        por_vencer = (
            SubscriptionStatus.objects.filter(
                status=SubscriptionStatus.Status.ACTIVE,
                current_period_end__gt=ahora,
                current_period_end__lte=horizonte,
            )
            .select_related("workspace", "workspace__owner")
            .order_by("current_period_end")
        )

        enviados = 0
        for subscription in por_vencer:
            if self._ya_avisado(subscription, dias):
                continue
            self._avisar(subscription, ahora)
            enviados += 1

        self.stdout.write(
            self.style.SUCCESS(f"{enviados} avisos de vencimiento enviados")
        )

    def _ya_avisado(self, subscription, dias):
        """True si ya se aviso de este periodo pagado.

        El aviso se manda una vez por periodo. Al renovar, el periodo pagado
        se corre 30 dias y el aviso anterior queda apuntando al periodo
        viejo, asi que el siguiente periodo vuelve a avisar.
        """
        return subscription.expiry_notified_for == subscription.current_period_end

    def _avisar(self, subscription, ahora):
        workspace = subscription.workspace
        owner = workspace.owner
        domain, protocol = site_base()
        send_gearstack_mail(
            subject=render_subject("emails/subscription_expiring_subject.txt"),
            to=owner.email,
            template="emails/subscription_expiring.txt",
            template_html="emails/subscription_expiring.html",
            context={
                "user": owner,
                "workspace": workspace,
                "subscription": subscription,
                "domain": domain,
                "protocol": protocol,
                "site_name": "GearStack",
            },
        )
        subscription.expiry_notified_for = subscription.current_period_end
        subscription.save(update_fields=["expiry_notified_for", "updated_at"])
