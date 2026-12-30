"""Fill empty translations in locale/<lang>/LC_MESSAGES/django.po using the AI provider.

    manage.py translate_ui --lang hi [--lang ar] [--batch 40] [--schema acme]

The AI provider (and the organisation's own LLM config) is resolved inside --schema when given.
Placeholders (%(name)s, %s, %d, {{ var }}, {name}) must survive unchanged, otherwise the string is skipped.
"""
from django.core.management.base import BaseCommand, CommandError

from apps.org.translate import translate_language


class Command(BaseCommand):
    help = "Translate empty msgstr entries with the AI provider, in batches."

    def add_arguments(self, parser):
        parser.add_argument("--lang", "-l", action="append", default=[], required=True)
        parser.add_argument("--batch", type=int, default=40)
        parser.add_argument("--schema", default="", help="Tenant schema whose AI provider is used")
        parser.add_argument("--limit", type=int, default=0, help="Stop after this many strings (0 = all)")

    def handle(self, *args, **opts):
        def run():
            for lang in opts["lang"]:
                stats = translate_language(lang, batch_size=opts["batch"], limit=opts["limit"] or None)
                self.stdout.write(self.style.SUCCESS(
                    f"{lang}: {stats['translated']} translated, {stats['fuzzy']} fuzzy, {stats['skipped']} skipped, "
                    f"{stats['remaining']} remaining"))

        if opts["schema"]:
            from django_tenants.utils import schema_context

            with schema_context(opts["schema"]):
                run()
        else:
            try:
                run()
            except Exception as exc:  # noqa: BLE001
                raise CommandError(str(exc)) from exc
