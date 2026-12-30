"""CLI fallback: create the first Org Admin and print the one-time temporary password."""
from django.core.management.base import BaseCommand, CommandError

from apps.tenancy import ops
from apps.tenancy.services import ProvisioningError


class Command(BaseCommand):
    help = "Create an Org Admin for a tenant; prints the temporary password once."

    def add_arguments(self, parser):
        parser.add_argument("--slug", required=True)
        parser.add_argument("--email", required=True)
        parser.add_argument("--name", required=True)

    def handle(self, *args, **opts):
        email = opts["email"].strip().lower()
        try:
            user_id, raw = ops.org_admin(opts["slug"], email, opts["name"], actor_type="system")
        except ProvisioningError as exc:
            raise CommandError(str(exc))
        if raw is None:
            self.stdout.write(self.style.WARNING(f"User {email} already exists ({user_id}); no password issued."))
            return
        self.stdout.write(self.style.SUCCESS(f"Org Admin created ({user_id})."))
        self.stdout.write(f"Temporary password (shown once, valid 24 hours): {raw}")
