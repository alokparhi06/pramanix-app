"""Extract translatable strings into locale/<lang>/LC_MESSAGES/django.po (pure Python, no GNU gettext).

    manage.py extract_messages --lang hi --lang ar
    manage.py extract_messages --all          # every language that already has a .po file
"""
from django.core.management.base import BaseCommand, CommandError

from apps.org import i18n_tools


class Command(BaseCommand):
    help = "Scan templates and Python code for translatable strings and merge them into .po files."

    def add_arguments(self, parser):
        parser.add_argument("--lang", "-l", action="append", default=[], help="Language code (repeatable)")
        parser.add_argument("--all", action="store_true", help="Update every existing .po file")

    def handle(self, *args, **opts):
        langs = list(dict.fromkeys(opts["lang"]))
        if opts["all"]:
            root = i18n_tools.locale_root()
            from django.utils.translation import to_language

            langs += [to_language(p.parent.parent.name) for p in sorted(root.glob("*/LC_MESSAGES/django.po"))]
            langs = list(dict.fromkeys(langs))
        if not langs:
            raise CommandError("Give at least one --lang code (or --all).")
        catalog = i18n_tools.extract_catalog()
        self.stdout.write(f"Found {len(catalog)} messages.")
        for lang in langs:
            stats = i18n_tools.merge_po(lang, catalog)
            self.stdout.write(self.style.SUCCESS(
                f"{lang}: {stats['total']} messages, {stats['new']} new, {stats['obsolete']} obsolete, "
                f"{stats['translated']} translated -> {i18n_tools.po_path(lang)}"))
