"""Compile every locale .po file to .mo with polib (no GNU msgfmt needed).

    manage.py compile_messages [--lang hi]
"""
from django.core.management.base import BaseCommand

from apps.org import i18n_tools


class Command(BaseCommand):
    help = "Compile .po files under LOCALE_PATHS into .mo files."

    def add_arguments(self, parser):
        parser.add_argument("--lang", "-l", action="append", default=[], help="Only these languages (repeatable)")

    def handle(self, *args, **opts):
        files = i18n_tools.compile_all(opts["lang"] or None)
        for f in files:
            self.stdout.write(self.style.SUCCESS(f"compiled {f}"))
        if not files:
            self.stdout.write("No .po files found.")
        i18n_tools.reload_translations()
