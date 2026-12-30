"""Judge0 client (PRD 7.13 COD, 8.8). Code runs only in Judge0 on a separate server, never in this process.

JUDGE0_MODE=fake simulates results WITHOUT executing anything: a case passes when the source is non-empty and
contains no "FAIL" marker; every case is a compile error when the source contains "COMPILE_ERROR". Extra markers
for demos: "TIME_LIMIT", "RUNTIME_ERROR".

Real mode uses the Judge0 CE batch API (base64), polls until every submission finishes, maps Judge0 statuses to
the six PRD statuses and compares output after trimming trailing whitespace per line and normalising line endings.
"""
from __future__ import annotations

import base64
import hashlib
import time
from dataclasses import dataclass, field

import requests
from django.conf import settings
from django.utils.translation import gettext as _

TIME_MIN_MS, TIME_MAX_MS = 1000, 10000
MEM_MIN_MB, MEM_MAX_MB = 64, 512
MAX_SOURCE_BYTES = 64 * 1024
MAX_OUTPUT_CHARS = 64 * 1024
BATCH_SIZE = 20
POLL_TIMEOUT_SECONDS = 90

ACCEPTED = "accepted"
WRONG_ANSWER = "wrong_answer"
TIME_LIMIT = "time_limit"
MEMORY_LIMIT = "memory_limit"
RUNTIME_ERROR = "runtime_error"
COMPILE_ERROR = "compile_error"
STATUSES = (ACCEPTED, WRONG_ANSWER, TIME_LIMIT, MEMORY_LIMIT, RUNTIME_ERROR, COMPILE_ERROR)


class Judge0Error(Exception):
    """Judge0 unavailable or rejected the batch (message safe to show to staff)."""


@dataclass
class CaseResult:
    case_id: object
    passed: bool
    status: str
    stdout: str = ""
    time_ms: int | None = None
    memory_kb: int | None = None
    compile_output: str = ""
    stderr: str = field(default="", repr=False)


def clamp_limits(time_limit_ms: int, memory_mb: int) -> tuple[int, int]:
    t = max(TIME_MIN_MS, min(TIME_MAX_MS, int(time_limit_ms or 2000)))
    m = max(MEM_MIN_MB, min(MEM_MAX_MB, int(memory_mb or 256)))
    return t, m


def normalise_output(text: str | None) -> str:
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = [ln.rstrip() for ln in lines]
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def outputs_match(actual: str | None, expected: str | None) -> bool:
    return normalise_output(actual) == normalise_output(expected)


def language_ids() -> dict[str, int]:
    """Language → Judge0 id: catalog_settings 'judge0_languages' when synced, else settings.JUDGE0_LANGUAGES."""
    mapping = dict(settings.JUDGE0_LANGUAGES)
    try:
        from apps.catalog.models import CatalogSetting

        row = CatalogSetting.objects.filter(key="judge0_languages").first()
        if row and isinstance(row.value, dict):
            mapping.update({k: int(v) for k, v in row.value.items()})
    except Exception:
        pass
    return mapping


# --------------------------------------------------------------------------------------------- fake mode
def _fake(source: str, cases: list) -> list[CaseResult]:
    out = []
    for case in cases:
        h = int(hashlib.sha256(f"{source}|{case.pk}".encode()).hexdigest()[:6], 16)
        t_ms, mem = 8 + h % 70, 9000 + h % 6000
        if "COMPILE_ERROR" in source:
            out.append(CaseResult(case.pk, False, COMPILE_ERROR, "", None, None,
                                  "error: simulated compile error (source contains COMPILE_ERROR)"))
        elif not source.strip() or "FAIL" in source:
            out.append(CaseResult(case.pk, False, WRONG_ANSWER, "", t_ms, mem))
        elif "TIME_LIMIT" in source:
            out.append(CaseResult(case.pk, False, TIME_LIMIT, "", None, mem))
        elif "RUNTIME_ERROR" in source:
            out.append(CaseResult(case.pk, False, RUNTIME_ERROR, "", t_ms, mem, "",
                                  "Traceback: simulated runtime error"))
        else:
            out.append(CaseResult(case.pk, True, ACCEPTED, case.expected_output or "", t_ms, mem))
    return out


# --------------------------------------------------------------------------------------------- real mode
def _headers() -> dict:
    h = {"Content-Type": "application/json"}
    if settings.JUDGE0_RAPIDAPI_HOST:
        h["X-RapidAPI-Host"] = settings.JUDGE0_RAPIDAPI_HOST
        h["X-RapidAPI-Key"] = settings.JUDGE0_TOKEN
    elif settings.JUDGE0_TOKEN:
        h["X-Auth-Token"] = settings.JUDGE0_TOKEN
    return h


def _b64(s: str) -> str:
    return base64.b64encode((s or "").encode("utf-8")).decode("ascii")


def _unb64(s: str | None) -> str:
    if not s:
        return ""
    try:
        return base64.b64decode(s).decode("utf-8", errors="replace")[:MAX_OUTPUT_CHARS]
    except (ValueError, TypeError):
        return ""


def _request(method: str, path: str, **kwargs):
    url = settings.JUDGE0_URL.rstrip("/") + path
    try:
        resp = requests.request(method, url, headers=_headers(), timeout=30, **kwargs)
    except requests.RequestException:
        raise Judge0Error(_("The code execution service is not reachable.")) from None
    if resp.status_code >= 400:
        raise Judge0Error(_("The code execution service returned an error (HTTP %(code)s).")
                          % {"code": resp.status_code})
    try:
        return resp.json()
    except ValueError:
        raise Judge0Error(_("The code execution service returned an unreadable response.")) from None


def map_status(sub: dict, expected: str, memory_limit_kb: int) -> tuple[str, bool]:
    """Judge0 status id → one of the six PRD statuses, plus passed flag (after our own output comparison)."""
    sid = int((sub.get("status") or {}).get("id") or 0)
    stdout = _unb64(sub.get("stdout"))
    stderr = _unb64(sub.get("stderr")) + _unb64(sub.get("message"))
    memory = sub.get("memory") or 0
    if sid in (3, 4):
        ok = outputs_match(stdout, expected)
        return (ACCEPTED if ok else WRONG_ANSWER), ok
    if sid == 5:
        return TIME_LIMIT, False
    if sid == 6:
        return COMPILE_ERROR, False
    low = stderr.lower()
    if (memory and memory >= memory_limit_kb * 0.95) or any(m in low for m in (
            "memoryerror", "outofmemoryerror", "out of memory", "heap out of memory", "cannot allocate memory")):
        return MEMORY_LIMIT, False
    return RUNTIME_ERROR, False


def _real(language_id: int, source: str, cases: list, time_ms: int, memory_mb: int) -> list[CaseResult]:
    results: list[CaseResult] = []
    mem_kb = memory_mb * 1024
    for start in range(0, len(cases), BATCH_SIZE):
        chunk = cases[start:start + BATCH_SIZE]
        payload = {"submissions": [{
            "language_id": language_id, "source_code": _b64(source), "stdin": _b64(c.input),
            "cpu_time_limit": round(time_ms / 1000, 3), "wall_time_limit": round(time_ms / 1000 * 3, 3),
            "memory_limit": mem_kb, "enable_network": False,
        } for c in chunk]}
        created = _request("POST", "/submissions/batch?base64_encoded=true", json=payload)
        tokens = [row.get("token") for row in created if isinstance(row, dict)]
        if len(tokens) != len(chunk) or not all(tokens):
            raise Judge0Error(_("The code execution service rejected the submission."))
        deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
        delay = 0.5
        while True:
            data = _request("GET", "/submissions/batch", params={
                "tokens": ",".join(tokens), "base64_encoded": "true",
                "fields": "token,stdout,stderr,status,time,memory,compile_output,message"})
            subs = data.get("submissions") or []
            if len(subs) == len(tokens) and all(int((s.get("status") or {}).get("id") or 0) > 2 for s in subs):
                break
            if time.monotonic() > deadline:
                raise Judge0Error(_("The code execution service did not finish in time."))
            time.sleep(delay)
            delay = min(2.0, delay * 1.5)
        by_token = {s.get("token"): s for s in subs}
        for case, token in zip(chunk, tokens, strict=False):
            sub = by_token.get(token) or {}
            status, passed = map_status(sub, case.expected_output, mem_kb)
            t = sub.get("time")
            time_val = int(float(t) * 1000) if t not in (None, "") else None
            if passed and time_val is not None and time_val > time_ms:
                status, passed = TIME_LIMIT, False
            results.append(CaseResult(case.pk, passed, status, _unb64(sub.get("stdout")), time_val,
                                      sub.get("memory"), _unb64(sub.get("compile_output"))[:4000],
                                      _unb64(sub.get("stderr"))[:4000]))
    return results


# --------------------------------------------------------------------------------------------- public API
def run_cases(language: str, source: str, cases: list, time_limit_ms: int, memory_mb: int) -> list[CaseResult]:
    """Run `source` against each ProblemTestCase. Limits are clamped to PRD 8.8 ranges."""
    cases = list(cases)
    if not cases:
        return []
    time_ms, mem_mb = clamp_limits(time_limit_ms, memory_mb)
    source = source or ""
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        msg = _("Source code is larger than 64 KB.")
        return [CaseResult(c.pk, False, COMPILE_ERROR, "", None, None, msg) for c in cases]
    ids = language_ids()
    if language not in ids:
        raise Judge0Error(_("Language %(lang)s is not configured for code execution.") % {"lang": language})
    if (settings.JUDGE0_MODE or "fake").lower() == "fake":
        return _fake(source, cases)
    if not source.strip():
        return [CaseResult(c.pk, False, WRONG_ANSWER) for c in cases]
    return _real(ids[language], source, cases, time_ms, mem_mb)
