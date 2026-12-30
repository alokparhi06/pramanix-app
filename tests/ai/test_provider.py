"""Provider layer: fake outputs per feature, retries, fallback, LlmCall logging (LLM-03/04)."""
from __future__ import annotations

import pytest

from apps.ai import provider
from apps.ai.prompts import SCHEMAS, get_prompt, validate_schema
from apps.ai.provider import AiError, TransientAiError, complete_json, cosine, embed

pytestmark = pytest.mark.django_db

VARS = {
    "jd_extract": {"title": "Senior Python Developer", "text": "Must have 5 years Python, Django. Nice to have: k8s",
                   "experience_min": 5, "experience_max": 9},
    "resume_parse": {"text": "Asha Rao\nData Engineer\nasha@example.com\n+1 415 555 0100\n6 years experience\n"
                             "Python, Apache Spark, SQL"},
    "mcq_generate": {"skill": "Python", "difficulty": "easy", "type": "mcq_single", "count": 3},
    "mcq_regenerate": {"skill": "SQL", "difficulty": "hard", "type": "mcq_multi", "count": 1,
                       "original": "Old question"},
    "coding_generate": {"skill": "Python", "difficulty": "medium"},
}


@pytest.mark.parametrize("feature", list(VARS))
def test_fake_returns_valid_json(tenant, catalog, feature):
    data = complete_json(feature, VARS[feature], language="hi")
    assert validate_schema(data, SCHEMAS[feature]) == []
    from apps.ai.models import LlmCall

    call = LlmCall.objects.get(feature=feature)
    assert call.outcome == "ok" and call.provider == "fake" and call.tokens_in > 0


def test_fake_feature_content(tenant, catalog):
    from apps.ai.services import validate_mcq

    jd = complete_json("jd_extract", VARS["jd_extract"])
    names = {s["name"]: s for s in jd["skills"]}
    assert names["Python"]["importance"] == "core" and names["Kubernetes"]["importance"] == "nice"
    assert jd["seniority"] == "senior"
    cv = complete_json("resume_parse", VARS["resume_parse"])
    assert cv["email"] == "asha@example.com" and cv["total_experience_years"] == 6
    assert {"Python", "Apache Spark", "SQL"} <= {s["name"] for s in cv["skills"]}
    for qtype in ("mcq_single", "mcq_multi", "true_false"):
        out = complete_json("mcq_generate", {**VARS["mcq_generate"], "type": qtype, "count": 4}, language="fr")
        assert len(out["questions"]) == 4
        assert len({q["text"] for q in out["questions"]}) == 4
        for q in out["questions"]:
            assert validate_mcq(q) == [], q
            assert q["language"] == "fr"
    code = complete_json("coding_generate", VARS["coding_generate"])
    vis = [c for c in code["test_cases"] if c["visibility"] == "visible"]
    hid = [c for c in code["test_cases"] if c["visibility"] == "hidden"]
    assert len(vis) >= 2 and len(hid) >= 5
    assert set(code["starter_codes"]) == {"csharp", "java", "python", "javascript"}


def test_fake_is_deterministic(tenant):
    a = complete_json("mcq_generate", {**VARS["mcq_generate"], "seed": 1})
    b = complete_json("mcq_generate", {**VARS["mcq_generate"], "seed": 1})
    assert a == b


def test_catalog_prompt_preferred(tenant, catalog):
    from apps.catalog.models import CatalogPrompt

    p = get_prompt("jd_extract")
    assert p.version == 1
    CatalogPrompt.objects.create(feature="jd_extract", version=7, system_prompt="S {{language_name}}",
                                 user_template="U", json_schema=SCHEMAS["jd_extract"], model_tier="nano")
    assert get_prompt("jd_extract").version == 7
    assert get_prompt("jd_extract").render({"language_name": "Hindi"})[0] == "S Hindi"


def _custom_config(fallback=True):
    from apps.core.security import encrypt
    from apps.org.models import LlmConfig

    cfg = LlmConfig.get_solo()
    cfg.mode = "custom"
    cfg.provider = "openai_compatible"
    cfg.api_key_enc = encrypt("sk-secret-value-123")
    cfg.model_small = "m-small"
    cfg.fallback_to_platform = fallback
    cfg.save()
    return cfg


def test_fallback_to_platform_and_logging(tenant, monkeypatch):
    from apps.ai.models import LlmCall

    _custom_config(fallback=True)
    real_chat = provider._chat

    def chat(cfg, *a, **kw):
        if cfg.provider == "openai_compatible":
            assert cfg.api_key == "sk-secret-value-123"
            raise AiError("HTTP 401: bad key sk-secret-value-123")
        return real_chat(cfg, *a, **kw)

    monkeypatch.setattr(provider, "_chat", chat)
    data = complete_json("mcq_generate", VARS["mcq_generate"])
    assert data["questions"]
    calls = list(LlmCall.objects.order_by("created_at"))
    assert [c.outcome for c in calls] == ["error", "ok"]  # auth error is not retried
    assert calls[0].provider == "openai_compatible" and not calls[0].via_fallback
    assert calls[1].provider == "fake" and calls[1].via_fallback
    assert all("sk-secret" not in c.error for c in calls)


def test_retries_then_fails_without_fallback(tenant, monkeypatch):
    from apps.ai.models import LlmCall

    _custom_config(fallback=False)
    attempts = []

    def chat(cfg, *a, **kw):
        attempts.append(1)
        raise TransientAiError("HTTP 503: busy")

    monkeypatch.setattr(provider, "_chat", chat)
    with pytest.raises(AiError):
        complete_json("jd_extract", VARS["jd_extract"])
    assert len(attempts) == 3
    assert LlmCall.objects.filter(outcome="error").count() == 3


def test_invalid_json_is_retried(tenant, monkeypatch):
    from apps.ai.models import LlmCall

    answers = iter(["not json", '{"skills": "wrong"}', '{"skills": [], "seniority": "mid"}'])
    monkeypatch.setattr(provider, "_chat", lambda *a, **kw: (next(answers), 5, 5))
    assert complete_json("jd_extract", VARS["jd_extract"]) == {"skills": [], "seniority": "mid"}
    assert list(LlmCall.objects.order_by("created_at").values_list("outcome", flat=True)) == \
        ["invalid", "invalid", "ok"]


def test_embed_and_cosine(tenant):
    a, b, c = embed(["python django developer", "Python Django developer", "kitchen chef cooking"])
    assert len(a) == provider.EMBED_DIM
    assert cosine(a, b) == pytest.approx(1.0)
    assert cosine(a, c) < 0.5
    assert cosine(None, a) == 0.0 and cosine([1.0], [1.0, 0.0]) == 0.0


def test_test_connection(tenant, monkeypatch):
    from apps.org.models import LlmConfig

    cfg = LlmConfig(mode="custom", provider="openai_compatible", model_small="m")
    ok, msg = provider.test_connection(cfg, api_key="")
    assert not ok
    monkeypatch.setattr(provider, "_chat", lambda *a, **kw: ('{"ok": true}', 1, 1))
    ok, msg = provider.test_connection(cfg, api_key="sk-abc")
    assert ok and "openai_compatible" in msg

    def boom(*a, **kw):
        raise AiError("HTTP 401 key=sk-abc")

    monkeypatch.setattr(provider, "_chat", boom)
    ok, msg = provider.test_connection(cfg, api_key="sk-abc")
    assert not ok and "sk-abc" not in msg
