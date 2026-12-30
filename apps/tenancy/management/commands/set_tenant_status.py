"""CLI fallback: suspend, reactivate or close a tenant."""
from django.core.management.base import BaseCommand, CommandError

from apps.tenancy import ops
from apps.tenancy.services import ProvisioningError


class Command(BaseCommand):
    help = "Set a tenant's status (suspended, active, closed)."

    def add_arguments(self, parser):
        parser.add_argument("--slug", required=True)
        parser.add_argument("--status", required=True, choices=["suspended", "active", "closed"])
        parser.add_argument("--reason", default="")

    def handle(self, *args, **opts):
        try:
            client = ops.change_status(opts["slug"], opts["status"], actor_type="system", reason=opts["reason"])
        except ProvisioningError as exc:
            raise CommandError(str(exc))
        msg = f"Tenant {client.slug} is now {client.status}."
        if client.status == "closed" and client.drop_after:
            msg += f" Schema will be dropped after {client.drop_after:%Y-%m-%d %H:%M} UTC."
        self.stdout.write(self.style.SUCCESS(msg))
