"""Pure-Python gettext tooling (GNU gettext is not required).

- extract_catalog(): scans templates (via Django's own templatize, so msgids match what Django looks up at
  runtime, including blocktranslate `with`, `count`, `trimmed` and `context`) and Python sources (ast) for
  translatable strings.
- merge_po(): writes / merges locale/<lang>/LC_MESSAGES/django.po, keeping translations and marking obsolete ones.
- compile_all(): compiles every .po under the locale paths to .mo with polib.
- translation_status(): % translated per language, for the Language settings tab.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

import polib
from django.conf import settings
from django.utils import timezone

DOMAIN = "django"

GETTEXT_FUNCS = {
    "_": "s", "gettext": "s", "gettext_lazy": "s", "gettext_noop": "s", "ugettext": "s", "ugettext_lazy": "s",
    "ngettext": "n", "ngettext_lazy": "n", "ungettext": "n", "ungettext_lazy": "n",
    "pgettext": "p", "pgettext_lazy": "p",
    "npgettext": "np", "npgettext_lazy": "np",
}
_TEMPLATE_CALL_RE = re.compile(r"\b(gettext|ngettext|pgettext|npgettext)\(")
_FORMAT_RE = re.compile(r"%(?:\([A-Za-z_][A-Za-z0-9_]*\))?[-#0 +]*\d*(?:\.\d+)?[sdifr]")

# Plural-Forms headers (CLDR / gettext conventions) for common languages; others fall back to two forms.
PLURAL_FORMS = {
    "ar": "nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);",
    "cs": "nplurals=3; plural=(n==1) ? 0 : (n>=2 && n<=4) ? 1 : 2;",
    "fr": "nplurals=2; plural=(n > 1);",
    "hi": "nplurals=2; plural=(n != 1);",
    "id": "nplurals=1; plural=0;",
    "ja": "nplurals=1; plural=0;",
    "ko": "nplurals=1; plural=0;",
    "pl": "nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "pt-br": "nplurals=2; plural=(n > 1);",
    "ru": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "th": "nplurals=1; plural=0;",
    "tr": "nplurals=2; plural=(n != 1);",
    "uk": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);",
    "vi": "nplurals=1; plural=0;",
    "zh-hans": "nplurals=1; plural=0;",
    "zh-hant": "nplurals=1; plural=0;",
}
DEFAULT_PLURAL_FORMS = "nplurals=2; plural=(n != 1);"


def plural_forms(lang: str) -> str:
    return PLURAL_FORMS.get(lang.lower(), PLURAL_FORMS.get(lang.split("-")[0].lower(), DEFAULT_PLURAL_FORMS))


def nplurals(lang: str) -> int:
    m = re.search(r"nplurals\s*=\s*(\d+)", plural_forms(lang))
    return int(m.group(1)) if m else 2


def locale_dir_name(lang: str) -> str:
    """Django language code -> locale directory name (pt-br -> pt_BR, zh-hans -> zh_Hans)."""
    from django.utils.translation import to_locale

    return to_locale(lang)


def base_dir() -> Path:
    return Path(settings.BASE_DIR)


def locale_root() -> Path:
    return Path(settings.LOCALE_PATHS[0]) if settings.LOCALE_PATHS else base_dir() / "locale"


def po_path(lang: str) -> Path:
    return locale_root() / locale_dir_name(lang) / "LC_MESSAGES" / f"{DOMAIN}.po"


# --------------------------------------------------------------------------------------------- extraction
@dataclass
class Message:
    msgid: str
    msgid_plural: str = ""
    msgctxt: str | None = None
    occurrences: list[tuple[str, str]] = field(default_factory=list)

    @property
    def key(self) -> tuple[str | None, str]:
        return (self.msgctxt, self.msgid)


def _add(catalog: dict, msg: Message) -> None:
    if not msg.msgid:
        return
    existing = catalog.get(msg.key)
    if existing is None:
        catalog[msg.key] = msg
        return
    existing.occurrences.extend(msg.occurrences)
    if msg.msgid_plural and not existing.msgid_plural:
        existing.msgid_plural = msg.msgid_plural


def _skip_string(text: str, i: int) -> int:
    """text[i] is the start of a (possibly u/b/r prefixed) Python string literal; return index after it."""
    while text[i] in "uUbBrR":
        i += 1
    quote = text[i]
    triple = text[i:i + 3] == quote * 3
    end_q = quote * 3 if triple else quote
    j = i + len(end_q)
    while j < len(text):
        if text[j] == "\\":
            j += 2
            continue
        if text.startswith(end_q, j):
            return j + len(end_q)
        j += 1
    raise ValueError("unterminated string")


def _call_args_end(text: str, start: int) -> int:
    """start is just after '('; return the index of the matching ')'."""
    depth, i = 1, start
    while i < len(text):
        c = text[i]
        if c in "'\"" or (c in "uUbBrR" and i + 1 < len(text) and text[i + 1] in "'\"" and not text[i - 1].isalnum()):
            i = _skip_string(text, i)
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced call")


def _message_from_call(kind: str, args: list) -> Message | None:
    def s(n):
        if len(args) > n and isinstance(args[n], ast.Constant) and isinstance(args[n].value, str):
            return args[n].value
        return None

    if kind == "s":
        return Message(s(0)) if s(0) is not None else None
    if kind == "n":
        return Message(s(0), s(1) or "") if s(0) is not None else None
    if kind == "p":
        return Message(s(1), msgctxt=s(0)) if s(1) is not None and s(0) is not None else None
    if kind == "np":
        return Message(s(1), s(2) or "", msgctxt=s(0)) if s(1) is not None and s(0) is not None else None
    return None


def extract_from_template(source: str, origin: str = "") -> list[Message]:
    from django.utils.translation.template import templatize

    code = templatize(source, origin=origin or None)
    found: list[Message] = []
    for m in _TEMPLATE_CALL_RE.finditer(code):
        name = m.group(1)
        try:
            end = _call_args_end(code, m.end())
            node = ast.parse(f"f({code[m.end():end]})", mode="eval").body
        except (ValueError, SyntaxError):
            continue
        msg = _message_from_call(GETTEXT_FUNCS[name], node.args)
        if msg is not None:
            msg.occurrences.append((origin, str(code.count("\n", 0, m.start()) + 1)))
            found.append(msg)
    return found


def extract_from_python(source: str, origin: str = "") -> list[Message]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    found: list[Message] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else None
        if name not in GETTEXT_FUNCS:
            continue
        msg = _message_from_call(GETTEXT_FUNCS[name], node.args)
        if msg is not None:
            msg.occurrences.append((origin, str(node.lineno)))
            found.append(msg)
    return found


def iter_sources(root: Path | None = None):
    root = root or base_dir()
    for path in sorted((root / "templates").rglob("*.html")):
        yield "template", path
    for path in sorted((root / "apps").rglob("*.py")):
        parts = set(path.parts)
        if "migrations" in parts or "__pycache__" in parts:
            continue
        yield "python", path


def extract_catalog(root: Path | None = None) -> dict[tuple[str | None, str], Message]:
    root = root or base_dir()
    catalog: dict[tuple[str | None, str], Message] = {}
    for kind, path in iter_sources(root):
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        msgs = extract_from_template(text, rel) if kind == "template" else extract_from_python(text, rel)
        for msg in msgs:
            _add(catalog, msg)
    return catalog


# --------------------------------------------------------------------------------------------- po files
def _new_po(lang: str) -> polib.POFile:
    po = polib.POFile(wrapwidth=0)
    po.metadata = {
        "Project-Id-Version": "pramanix-app",
        "Report-Msgid-Bugs-To": "",
        "POT-Creation-Date": timezone.now().strftime("%Y-%m-%d %H:%M%z"),
        "PO-Revision-Date": timezone.now().strftime("%Y-%m-%d %H:%M%z"),
        "Last-Translator": "",
        "Language-Team": "",
        "Language": lang,
        "MIME-Version": "1.0",
        "Content-Type": "text/plain; charset=UTF-8",
        "Content-Transfer-Encoding": "8bit",
        "Plural-Forms": plural_forms(lang),
    }
    return po


def load_po(lang: str) -> polib.POFile:
    path = po_path(lang)
    if path.exists():
        po = polib.pofile(str(path), wrapwidth=0)
        po.metadata.setdefault("Plural-Forms", plural_forms(lang))
        po.metadata.setdefault("Language", lang)
        return po
    return _new_po(lang)


def _flags_for(msg: Message) -> list[str]:
    return ["python-format"] if _FORMAT_RE.search(msg.msgid) or _FORMAT_RE.search(msg.msgid_plural) else []


def merge_po(lang: str, catalog: dict) -> dict:
    """Merge extracted messages into the language's .po. Returns counts {total, new, obsolete, translated}."""
    po = load_po(lang)
    n = nplurals(lang)
    by_key = {(e.msgctxt, e.msgid): e for e in po}
    new = 0
    for key, msg in catalog.items():
        entry = by_key.get(key)
        if entry is None:
            entry = polib.POEntry(msgid=msg.msgid, msgctxt=msg.msgctxt, msgstr="")
            if msg.msgid_plural:
                entry.msgid_plural = msg.msgid_plural
                entry.msgstr_plural = {i: "" for i in range(n)}
            po.append(entry)
            new += 1
        else:
            entry.obsolete = False
            if msg.msgid_plural and not entry.msgid_plural:
                entry.msgid_plural = msg.msgid_plural
                entry.msgstr_plural = {i: "" for i in range(n)}
                entry.msgstr = ""
        entry.occurrences = sorted(set(msg.occurrences))[:12]
        for flag in _flags_for(msg):
            if flag not in entry.flags:
                entry.flags.append(flag)
    obsolete = 0
    for entry in po:
        if (entry.msgctxt, entry.msgid) not in catalog and not entry.obsolete:
            entry.obsolete = True
            obsolete += 1
    po.metadata["POT-Creation-Date"] = timezone.now().strftime("%Y-%m-%d %H:%M%z")
    path = po_path(lang)
    path.parent.mkdir(parents=True, exist_ok=True)
    po.sort(key=lambda e: (e.obsolete, e.msgctxt or "", e.msgid))
    po.save(str(path))
    active = [e for e in po if not e.obsolete]
    return {"total": len(active), "new": new, "obsolete": obsolete,
            "translated": sum(1 for e in active if e.translated())}


def compile_all(langs: list[str] | None = None) -> list[Path]:
    out: list[Path] = []
    roots = [Path(p) for p in settings.LOCALE_PATHS] or [locale_root()]
    wanted = {locale_dir_name(lang) for lang in langs} if langs else None
    for root in roots:
        for po_file in sorted(root.glob("*/LC_MESSAGES/*.po")):
            if wanted is not None and po_file.parent.parent.name not in wanted:
                continue
            mo_file = po_file.with_suffix(".mo")
            polib.pofile(str(po_file)).save_as_mofile(str(mo_file))
            out.append(mo_file)
    return out


def reload_translations() -> None:
    """Drop Django's in-process translation caches so freshly compiled .mo files are used."""
    import gettext as gettext_module

    from asgiref.local import Local
    from django.utils.translation import trans_real

    gettext_module._translations = {}
    trans_real._translations = {}
    trans_real._default = None
    trans_real._active = Local()
    try:
        trans_real.check_for_language.cache_clear()
    except AttributeError:
        pass


def translation_status(langs: list[str]) -> list[dict]:
    """[{code, name, total, translated, fuzzy, percent, has_file}] for the Language settings tab."""
    from apps.core.i18n import language_name

    rows = []
    for code in langs:
        path = po_path(code)
        row = {"code": code, "name": language_name(code), "total": 0, "translated": 0, "fuzzy": 0,
               "percent": 0, "has_file": path.exists(), "source": code == settings.LANGUAGE_CODE}
        if row["source"]:
            row["percent"] = 100
        elif path.exists():
            po = polib.pofile(str(path))
            active = [e for e in po if not e.obsolete]
            row["total"] = len(active)
            row["translated"] = sum(1 for e in active if e.translated())
            row["fuzzy"] = sum(1 for e in active if "fuzzy" in e.flags)
            row["percent"] = round(100 * row["translated"] / row["total"]) if row["total"] else 0
        rows.append(row)
    return rows


# --------------------------------------------------------------------------------------------- placeholders
_PLACEHOLDER_RE = re.compile(r"%\([A-Za-z_][A-Za-z0-9_]*\)[sdif]|%[sdif]|\{\{\s*[^}]+?\s*\}\}|\{[A-Za-z_][A-Za-z0-9_]*\}")


def placeholders(text: str) -> list[str]:
    return sorted(p.replace(" ", "") for p in _PLACEHOLDER_RE.findall(text or ""))


def placeholders_match(source: str, translation: str) -> bool:
    return placeholders(source) == placeholders(translation)
