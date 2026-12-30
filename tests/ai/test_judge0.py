"""Judge0 client: fake mode, output comparison, status mapping, real batch flow with mocked HTTP (PRD 8.8)."""
from __future__ import annotations

import base64

import pytest

from apps.ai import judge0
from apps.ai.judge0 import clamp_limits, map_status, outputs_match, run_cases


class Case:
    def __init__(self, pk, inp="1\n", out="2\n"):
        self.pk, self.input, self.expected_output = pk, inp, out


CASES = [Case(1), Case(2)]


@pytest.fixture(autouse=True)
def _no_catalog_lookup(monkeypatch, settings):
    settings.JUDGE0_MODE = "fake"
    monkeypatch.setattr(judge0, "language_ids", lambda: dict(settings.JUDGE0_LANGUAGES))


def test_fake_pass_fail_compile():
    ok = run_cases("python", "print(2)", CASES, 2000, 256)
    assert all(r.passed and r.status == "accepted" for r in ok)
    fail = run_cases("python", "print(3)  # FAIL", CASES, 2000, 256)
    assert all(not r.passed and r.status == "wrong_answer" for r in fail)
    ce = run_cases("java", "COMPILE_ERROR", CASES, 2000, 256)
    assert all(r.status == "compile_error" and r.compile_output for r in ce)
    assert all(r.status == "wrong_answer" for r in run_cases("python", "  ", CASES, 2000, 256))
    assert run_cases("python", "x", [], 2000, 256) == []


def test_unknown_language_and_source_limit():
    with pytest.raises(judge0.Judge0Error):
        run_cases("cobol", "x", CASES, 2000, 256)
    big = run_cases("python", "x" * (64 * 1024 + 1), CASES, 2000, 256)
    assert all(r.status == "compile_error" for r in big)


def test_output_compare_rule():
    assert outputs_match("1 2 \r\n3\t\r\n\r\n", "1 2\n3")
    assert outputs_match("a\rb\n", "a\nb")
    assert not outputs_match(" 1", "1")
    assert not outputs_match("1\n\n2", "1\n2")


def test_clamp():
    assert clamp_limits(10, 10) == (1000, 64)
    assert clamp_limits(99999, 4096) == (10000, 512)


def _b(s):
    return base64.b64encode(s.encode()).decode()


def test_status_mapping():
    assert map_status({"status": {"id": 3}, "stdout": _b("2\n")}, "2", 262144) == ("accepted", True)
    assert map_status({"status": {"id": 3}, "stdout": _b("5")}, "2", 262144) == ("wrong_answer", False)
    assert map_status({"status": {"id": 5}}, "2", 262144) == ("time_limit", False)
    assert map_status({"status": {"id": 6}}, "2", 262144) == ("compile_error", False)
    assert map_status({"status": {"id": 11}, "stderr": _b("MemoryError")}, "2", 262144) == ("memory_limit", False)
    assert map_status({"status": {"id": 11}, "stderr": _b("ZeroDivisionError")}, "2", 262144) == \
        ("runtime_error", False)


def test_real_mode_batch(monkeypatch, settings):
    settings.JUDGE0_MODE = "judge0"
    settings.JUDGE0_TOKEN = "tok"
    settings.JUDGE0_RAPIDAPI_HOST = ""
    seen = {}

    class Resp:
        def __init__(self, data):
            self.status_code, self._data = 200, data

        def json(self):
            return self._data

    def fake_request(method, url, headers=None, timeout=None, json=None, params=None):
        seen.setdefault("headers", headers)
        if method == "POST":
            seen["payload"] = json
            return Resp([{"token": "t1"}, {"token": "t2"}])
        return Resp({"submissions": [
            {"token": "t1", "status": {"id": 3}, "stdout": _b("2\n"), "time": "0.01", "memory": 3000},
            {"token": "t2", "status": {"id": 3}, "stdout": _b("9\n"), "time": "0.02", "memory": 3000},
        ]})

    monkeypatch.setattr(judge0.requests, "request", fake_request)
    res = run_cases("python", "print(2)", CASES, 500, 1000)
    assert [r.status for r in res] == ["accepted", "wrong_answer"]
    assert seen["headers"]["X-Auth-Token"] == "tok"
    sub = seen["payload"]["submissions"][0]
    assert sub["language_id"] == 71 and sub["cpu_time_limit"] == 1.0 and sub["memory_limit"] == 512 * 1024
    assert base64.b64decode(sub["source_code"]).decode() == "print(2)"
