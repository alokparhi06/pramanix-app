"""AI-assisted UI translation of the install's .po files (used by `translate_ui` and org.translate_language).

Contract with the provider: feature "ui_translate", variables
    {"target_language": "hi", "target_language_name": "Hindi", "strings": ["Dashboard", ...],
     "instructions": "..."}
The model answers a JSON object mapping each source string to its translation, either directly
{"Dashboard": "डैशबोर्ड"} or under "translations". A value may also be {"text": "...", "unsure": true}
to ask for review (the entry is then marked fuzzy and not used at runtime until reviewed).
"""
from __future__ import annotations

import logging

from django.utils import translation

from . import i18n_tools

log = logging.getLogger("pramanix.org.i18n")

INSTRUCTIONS = (
    "Translate each user-interface string of a hiring-assessment web application into the target language. "
    "Return one JSON object whose keys are the exact source strings and whose values are the translations. "
    "Keep placeholders exactly as written: %(name)s, %s, %d, {{ var }}, {name}. Keep product names (Pramanix, "
    "Blue Link Technology), code identifiers and email addresses unchanged. Use concise, natural UI wording. If you are not "
    "sure about a string, return {\"text\": \"<translation>\", \"unsure\": true} for it."
)


def _language_label(code: str) -> str:
    try:
        return translation.get_language_info(code)["name"]
    except KeyError:
        return code


def _direct_call(lang: str, strings: list[str]) -> dict:
    """No 'ui_translate' prompt defined: talk to the configured provider with a plain JSON contract."""
    import json

    from apps.ai import provider

    user_msg = (f"Target language: {_language_label(lang)} ({lang}).\n"
                f"Strings (JSON array):\n{json.dumps(strings, ensure_ascii=False)}")
    last_exc: Exception | None = None
    for cfg in provider._configs():
        model = cfg.model_for("nano") if cfg.provider != "fake" else "fake-nano"
        try:
            text, _tin, _tout = provider._chat(cfg, model, INSTRUCTIONS, user_msg, feature="ui_translate",
                                               variables={"strings": strings, "target_language": lang})
            return provider.parse_json(text)
        except Exception as exc:  # noqa: BLE001 - try the fallback config next
            last_exc = exc
    raise last_exc or RuntimeError("no AI provider configured")


def _call_provider(lang: str, strings: list[str]) -> dict:
    from apps.ai.provider import complete_json  # lazy: the ai module may not be installed yet

    try:
        data = complete_json("ui_translate", {
            "target_language": lang,
            "target_language_name": _language_label(lang),
            "strings": strings,
            "instructions": INSTRUCTIONS,
        }, tier="nano", language=lang)
    except KeyError:  # feature prompt not defined in catalog or built-in defaults
        data = _direct_call(lang, strings)
    if isinstance(data, dict) and isinstance(data.get("translations"), dict):
        data = data["translations"]
    return data if isinstance(data, dict) else {}


def _parse_value(value) -> tuple[str, bool]:
    if isinstance(value, dict):
        text = value.get("text") or value.get("translation") or ""
        return (str(text), bool(value.get("unsure") or value.get("fuzzy")))
    if isinstance(value, str):
        return value, False
    return "", False


def translate_language(lang: str, *, batch_size: int = 40, limit: int | None = None, provider=None) -> dict:
    """Translate untranslated entries of one language's .po file; compiles the .mo afterwards."""
    path = i18n_tools.po_path(lang)
    if not path.exists():
        i18n_tools.merge_po(lang, i18n_tools.extract_catalog())
    po = i18n_tools.load_po(lang)
    n = i18n_tools.nplurals(lang)
    call = provider or _call_provider

    # source string -> list of (entry, slot) where slot is None (msgstr) or a plural index group
    pending: dict[str, list[tuple]] = {}
    for entry in po:
        if entry.obsolete or "fuzzy" in entry.flags:
            continue
        if entry.msgid_plural:
            if all(entry.msgstr_plural.get(i) for i in range(n)):
                continue
            pending.setdefault(entry.msgid, []).append((entry, "singular"))
            pending.setdefault(entry.msgid_plural, []).append((entry, "plural"))
        elif not entry.msgstr:
            pending.setdefault(entry.msgid, []).append((entry, None))

    sources = list(pending)
    if limit:
        sources = sources[:limit]
    stats = {"translated": 0, "fuzzy": 0, "skipped": 0, "remaining": 0}
    for start in range(0, len(sources), max(1, batch_size)):
        batch = sources[start:start + batch_size]
        try:
            result = call(lang, batch)
        except Exception as exc:  # noqa: BLE001 - AiError or provider outage: keep what we have
            log.warning("ui_translate batch failed for %s: %s", lang, exc)
            stats["skipped"] += len(batch)
            continue
        for src in batch:
            text, unsure = _parse_value(result.get(src))
            text = text.strip("\n") if text else ""
            if not text or not i18n_tools.placeholders_match(src, text):
                stats["skipped"] += 1
                continue
            for entry, slot in pending[src]:
                if slot is None:
                    entry.msgstr = text
                elif slot == "singular":
                    entry.msgstr_plural[0] = text
                else:  # every non-singular plural form gets the plural translation
                    for i in range(1, n):
                        entry.msgstr_plural[i] = text
                if unsure and "fuzzy" not in entry.flags:
                    entry.flags.append("fuzzy")
            stats["fuzzy" if unsure else "translated"] += 1
    po.save(str(path))
    po = i18n_tools.load_po(lang)
    stats["remaining"] = sum(1 for e in po if not e.obsolete and not e.translated() and "fuzzy" not in e.flags)
    i18n_tools.compile_all([lang])
    i18n_tools.reload_translations()
    return stats
