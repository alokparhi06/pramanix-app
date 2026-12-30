"""Export one tenant schema with pg_dump (moving a client, or before closing). PG_DUMP env sets the executable."""
from django.core.management.base import BaseCommand, CommandError

from apps.tenancy.export import ExportError, export_schema
from apps.tenancy.services import ProvisioningError, get_client


class Command(BaseCommand):
    help = "pg_dump --schema=<tenant schema> to a custom-format dump file."

    def add_arguments(self, parser):
        parser.add_argument("--slug", required=True)
        parser.add_argument("--output", default="", help="Dump file path (default exports/<slug>-<time>.dump)")

    def handle(self, *args, **opts):
        try:
            client = get_client(opts["slug"])
            path = export_schema(client.schema_name, client.slug, opts["output"] or None)
        except (ProvisioningError, ExportError) as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS(f"Exported {client.slug} ({client.schema_name}) to {path}"))
