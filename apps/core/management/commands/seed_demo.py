"""Development seed: public row, a 'demo' tenant and its first Org Admin + HR user.

    python manage.py seed_demo            -> http://demo.localhost:8000
"""
from django.core.management.base import BaseCommand
from django_tenants.utils import schema_context

from apps.tenancy import services


class Command(BaseCommand):
    help = "Create the public client and a demo tenant with dev users (development only)."

    def add_arguments(self, parser):
        parser.add_argument("--slug", default="demo")
        parser.add_argument("--name", default="Demo Technologies")
        parser.add_argument("--password", default="Demo@12345")

    def handle(self, *args, **opts):
        from apps.accounts.models import Role, User

        services.ensure_public_client()
        res = services.create_client(opts["slug"], opts["name"])
        with schema_context(res.client.schema_name):
            for email, name, role in [(f"admin@{opts['slug']}.test", "Asha Admin", Role.ORG_ADMIN),
                                      (f"hr@{opts['slug']}.test", "Ravi Recruiter", Role.HR)]:
                user = User.objects.filter(email=email).first() or User(email=email, name=name, role=role)
                user.set_permanent_password(opts["password"])
                user.save()
                self.stdout.write(f"  {role:10} {email} / {opts['password']}")
        self.stdout.write(self.style.SUCCESS(
            f"Tenant '{opts['slug']}' ready (schema {res.client.schema_name}). Open http://{opts['slug']}.localhost:8000"))
