"""AI provider layer (PRD LLM-01..04).

`complete_json(feature, variables)` renders the feature's prompt, calls the organisation's provider (LlmConfig
mode=custom, key decrypted at call time) or the install default (settings.AI_*), parses and schema-checks the JSON
answer, retries transient failures and invalid answers up to 3 times with backoff, falls back to the platform
default when the organisation's provider fails and `fallback_to_platform` is on, and logs every call in LlmCall.
API keys are never logged or included in error messages.

Providers: fake (offline, deterministic), azure_openai, openai_compatible, ollama (OpenAI SDK), anthropic
(Messages API over HTTP), gemini (REST).
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import time
import uuid
from dataclasses import dataclass

import requests
from django.conf import settings
from django.db import connection
from django.utils.translation import gettext as _

from . import fake
from .prompts import get_prompt, validate_schema

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
EMBED_DIM = 256

LANGUAGE_NAMES = {
    "en": "English", "hi": "Hindi", "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "mr": "Marathi", "gu": "Gujarati",
    "kn": "Kannada", "ml": "Malayalam", "pa": "Punjabi", "ur": "Urdu", "ar": "Arabic", "fr": "French",
    "de": "German", "es": "Spanish", "pt": "Portuguese", "it": "Italian", "nl": "Dutch", "ru": "Russian",
    "ja": "Japanese", "ko": "Korean", "zh-hans": "Simplified Chinese", "zh-hant": "Traditional Chinese",
    "tr": "Turkish", "pl": "Polish", "sv": "Swedish", "id": "Indonesian", "vi": "Vietnamese", "th": "Thai",
    "he": "Hebrew", "fa": "Persian", "uk": "Ukrainian",
}


class AiError(Exception):
    """AI call failed after retries (message is safe to show to staff)."""


class TransientAiError(AiError):
    """Network error, timeout, rate limit or 5xx: worth retrying."""


class InvalidAnswer(AiError):
    """The model answered, but not with JSON matching the schema."""


def language_name(code: str) -> str:
    code = (code or "en").lower()
    if code in LANGUAGE_NAMES:
        return LANGUAGE_NAMES[code]
    try:
        from django.conf.locale import LANG_INFO

        info = LANG_INFO.get(code) or LANG_INFO.get(code.split("-")[0]) or {}
        return info.get("name") or code
    except Exception:
        return code


# ----------------------------------------------------------------------------------------- configuration
@dataclass
class ProviderConfig:
    provider: str
    base_url: str = ""
    api_key: str = ""
    api_version: str = ""
    model_small: str = ""
    model_large: str = ""
    model_embedding: str = ""
    is_platform: bool = True
    fallback_to_platform: bool = False

    def model_for(self, tier: str) -> str:
        if tier == "gen":
            return self.model_large or self.model_small
        return self.model_small or self.model_large


def platform_config() -> ProviderConfig:
    return ProviderConfig(
        provider=(settings.AI_PROVIDER or "fake").lower(), base_url=settings.AI_BASE_URL, api_key=settings.AI_API_KEY,
        api_version=settings.AI_API_VERSION, model_small=settings.AI_MODEL_SMALL, model_large=settings.AI_MODEL_LARGE,
        model_embedding=settings.AI_MODEL_EMBEDDING, is_platform=True,
    )


def config_from_llm(cfg, api_key: str | None = None) -> ProviderConfig:
    from apps.core.security import decrypt

    key = api_key if api_key is not None else (decrypt(cfg.api_key_enc) if cfg.api_key_enc else "")
    return ProviderConfig(
        provider=cfg.provider, base_url=cfg.base_url, api_key=key, api_version=cfg.api_version,
        model_small=cfg.model_small, model_large=cfg.model_large, model_embedding=cfg.model_embedding,
        is_platform=False, fallback_to_platform=cfg.fallback_to_platform,
    )


def _in_tenant() -> bool:
    return getattr(connection, "schema_name", "public") != "public"


def org_config() -> ProviderConfig | None:
    """The organisation's own provider when LlmConfig.mode == custom, else None."""
    if not _in_tenant():
        return None
    from apps.org.models import LlmConfig

    cfg = LlmConfig.objects.filter(id=1).first()
    if cfg is None or cfg.mode != "custom" or not cfg.provider:
        return None
    try:
        return config_from_llm(cfg)
    except Exception:  # undecryptable key: treat as a failing provider so fallback applies
        log.warning("LlmConfig key could not be decrypted")
        return config_from_llm(cfg, api_key="")


def _configs() -> list[ProviderConfig]:
    org = org_config()
    if org is None:
        return [platform_config()]
    return [org, platform_config()] if org.fallback_to_platform else [org]


# ----------------------------------------------------------------------------------------- logging
def _related(related) -> tuple[str, uuid.UUID | None]:
    if related is None:
        return "", None
    rid = getattr(related, "pk", None)
    if not isinstance(rid, uuid.UUID):
        try:
            rid = uuid.UUID(str(rid))
        except (TypeError, ValueError):
            rid = None
    return related._meta.model_name[:40], rid


def _log_call(*, feature, cfg: ProviderConfig, model, via_fallback, tokens_in, tokens_out, latency_ms, outcome,
              error="", related=None, user=None) -> None:
    if not _in_tenant():
        return
    from .models import LlmCall

    rtype, rid = _related(related)
    try:
        LlmCall.objects.create(
            feature=feature[:60], provider=cfg.provider[:30], model=(model or "")[:100], via_fallback=via_fallback,
            tokens_in=max(0, int(tokens_in or 0)), tokens_out=max(0, int(tokens_out or 0)),
            latency_ms=max(0, int(latency_ms)), outcome=outcome, error=_scrub(error, cfg)[:2000],
            related_type=rtype, related_id=rid,
            created_by=user if getattr(user, "is_authenticated", False) and getattr(user, "pk", None) else None,
        )
    except Exception:  # never let logging break the AI call
        log.exception("Could not write LlmCall")


def _scrub(message: str, cfg: ProviderConfig) -> str:
    msg = str(message or "")
    for secret in (cfg.api_key, settings.AI_API_KEY):
        if secret and len(secret) >= 4:
            msg = msg.replace(secret, "***")
    return re.sub(r"(api[_-]?key|key|token|authorization)=([^&\s]+)", r"\1=***", msg, flags=re.IGNORECASE)


# ----------------------------------------------------------------------------------------- JSON parsing
def parse_json(text: str) -> dict:
    if isinstance(text, dict):
        return text
    s = (text or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", s, re.DOTALL)
    if fence:
        s = fence.group(1)
    try:
        data = json.loads(s)
    except json.JSONDecodeError:
        start, end = s.find("{"), s.rfind("}")
        if start < 0 or end <= start:
            raise InvalidAnswer(_("The AI answer was not valid JSON.")) from None
        try:
            data = json.loads(s[start:end + 1])
        except json.JSONDecodeError:
            raise InvalidAnswer(_("The AI answer was not valid JSON.")) from None
    if not isinstance(data, dict):
        raise InvalidAnswer(_("The AI answer was not a JSON object."))
    return data


# ----------------------------------------------------------------------------------------- transports
def _timeout() -> int:
    return int(getattr(settings, "AI_TIMEOUT_SECONDS", 60))


def _http_error(resp) -> AiError:
    code = resp.status_code
    try:
        detail = resp.json()
        detail = detail.get("error", detail)
        if isinstance(detail, dict):
            detail = detail.get("message") or detail.get("type") or ""
    except ValueError:
        detail = resp.text[:200]
    msg = f"HTTP {code}: {detail}"
    if code == 429 or code >= 500:
        return TransientAiError(msg)
    return AiError(msg)


def _post(url, *, headers, payload) -> dict:
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=_timeout())
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise TransientAiError(f"{type(exc).__name__}") from None
    except requests.RequestException as exc:
        raise AiError(type(exc).__name__) from None
    if resp.status_code >= 400:
        raise _http_error(resp)
    try:
        return resp.json()
    except ValueError:
        raise InvalidAnswer(_("The AI service returned an unreadable response.")) from None


def _openai_client(cfg: ProviderConfig):
    import openai

    if cfg.provider == "azure_openai":
        return openai.AzureOpenAI(api_key=cfg.api_key or "missing", api_version=cfg.api_version or "2024-10-21",
                                  azure_endpoint=cfg.base_url, timeout=_timeout(), max_retries=0)
    if cfg.provider == "ollama":
        base = (cfg.base_url or "http://localhost:11434").rstrip("/")
        if not base.endswith("/v1"):
            base += "/v1"
        return openai.OpenAI(api_key=cfg.api_key or "ollama", base_url=base, timeout=_timeout(), max_retries=0)
    return openai.OpenAI(api_key=cfg.api_key or "missing", base_url=cfg.base_url or None, timeout=_timeout(),
                         max_retries=0)


def _openai_call(fn):
    import openai

    try:
        return fn()
    except (openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError,
            openai.InternalServerError) as exc:
        raise TransientAiError(type(exc).__name__) from None
    except openai.APIStatusError as exc:
        raise AiError(f"HTTP {exc.status_code}: {type(exc).__name__}") from None
    except openai.OpenAIError as exc:
        raise AiError(type(exc).__name__) from None


def _chat(cfg: ProviderConfig, model: str, system: str, user: str, *, feature: str, variables: dict,
          json_mode: bool = True) -> tuple[str, int, int]:
    """Return (text, tokens_in, tokens_out)."""
    p = cfg.provider
    if p == "fake":
        data = fake.complete(feature, variables)
        text = json.dumps(data, ensure_ascii=False)
        return text, (len(system) + len(user)) // 4, len(text) // 4
    if not model:
        raise AiError(_("No model is configured for this AI provider."))
    if p in ("azure_openai", "openai_compatible", "ollama"):
        client = _openai_client(cfg)
        kwargs = {"model": model, "messages": [{"role": "system", "content": system},
                                               {"role": "user", "content": user}], "temperature": 0.4}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        resp = _openai_call(lambda: client.chat.completions.create(**kwargs))
        text = resp.choices[0].message.content or ""
        usage = getattr(resp, "usage", None)
        return text, getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0
    if p == "anthropic":
        base = (cfg.base_url or "https://api.anthropic.com").rstrip("/")
        data = _post(f"{base}/v1/messages",
                     headers={"x-api-key": cfg.api_key, "anthropic-version": "2023-06-01",
                              "content-type": "application/json"},
                     payload={"model": model, "max_tokens": 8192, "system": system,
                              "messages": [{"role": "user", "content": user}]})
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage") or {}
        return text, usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    if p == "gemini":
        base = (cfg.base_url or "https://generativelanguage.googleapis.com").rstrip("/")
        payload = {"systemInstruction": {"parts": [{"text": system}]},
                   "contents": [{"role": "user", "parts": [{"text": user}]}],
                   "generationConfig": {"temperature": 0.4}}
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"
        data = _post(f"{base}/v1beta/models/{model}:generateContent",
                     headers={"x-goog-api-key": cfg.api_key, "content-type": "application/json"}, payload=payload)
        cands = data.get("candidates") or []
        parts = (cands[0].get("content") or {}).get("parts", []) if cands else []
        text = "".join(pt.get("text", "") for pt in parts)
        usage = data.get("usageMetadata") or {}
        return text, usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0)
    raise AiError(_("Unknown AI provider: %(provider)s") % {"provider": p})


def _backoff(attempt: int) -> None:
    base = float(getattr(settings, "AI_RETRY_BACKOFF_SECONDS", 1.0))
    if base > 0:
        time.sleep(base * (2 ** (attempt - 1)))


# ----------------------------------------------------------------------------------------- public API
def complete_json(feature: str, variables: dict, *, tier: str = "nano", language: str = "en",
                  related=None, user=None) -> dict:
    """Run `feature`'s prompt and return the validated JSON object; raises AiError after retries."""
    prompt = get_prompt(feature)
    effective_tier = "gen" if "gen" in (tier, prompt.tier) else "nano"
    variables = {**variables, "language": language or "en", "language_name": language_name(language)}
    system, user_msg = prompt.render(variables)
    errors: list[str] = []
    for idx, cfg in enumerate(_configs()):
        model = cfg.model_for(effective_tier) if cfg.provider != "fake" else f"fake-{effective_tier}"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            started = time.monotonic()
            tin = tout = 0
            try:
                text, tin, tout = _chat(cfg, model, system, user_msg, feature=feature,
                                        variables={**variables, "attempt": attempt})
                data = parse_json(text)
                problems = validate_schema(data, prompt.schema)
                if problems:
                    raise InvalidAnswer(_("The AI answer did not match the expected format: %(problems)s")
                                        % {"problems": "; ".join(problems[:5])})
            except InvalidAnswer as exc:
                _log_call(feature=feature, cfg=cfg, model=model, via_fallback=idx > 0, tokens_in=tin, tokens_out=tout,
                          latency_ms=(time.monotonic() - started) * 1000, outcome="invalid", error=str(exc),
                          related=related, user=user)
                errors.append(str(exc))
                continue
            except TransientAiError as exc:
                _log_call(feature=feature, cfg=cfg, model=model, via_fallback=idx > 0, tokens_in=tin, tokens_out=tout,
                          latency_ms=(time.monotonic() - started) * 1000, outcome="error", error=str(exc),
                          related=related, user=user)
                errors.append(_scrub(str(exc), cfg))
                if attempt < MAX_ATTEMPTS:
                    _backoff(attempt)
                continue
            except AiError as exc:  # permanent for this provider (auth, bad model, bad request)
                _log_call(feature=feature, cfg=cfg, model=model, via_fallback=idx > 0, tokens_in=tin, tokens_out=tout,
                          latency_ms=(time.monotonic() - started) * 1000, outcome="error", error=str(exc),
                          related=related, user=user)
                errors.append(_scrub(str(exc), cfg))
                break
            _log_call(feature=feature, cfg=cfg, model=model, via_fallback=idx > 0, tokens_in=tin, tokens_out=tout,
                      latency_ms=(time.monotonic() - started) * 1000, outcome="ok", related=related, user=user)
            return data
    detail = errors[-1] if errors else ""
    raise AiError(_("The AI service could not complete the request. %(detail)s") % {"detail": detail})


# ----------------------------------------------------------------------------------------- embeddings
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "is", "are", "be", "as", "at", "by",
         "it", "this", "that", "from", "we", "you", "our", "your", "will", "can", "which", "what", "who", "has",
         "have", "not", "but", "if", "into", "its", "their", "they", "was", "were", "all", "any", "so"}


def local_embedding(text: str, dim: int = EMBED_DIM) -> list[float]:
    """Deterministic hashed bag-of-words vector (L2-normalised). Used by the fake provider and as a fallback."""
    vec = [0.0] * dim
    counts: dict[str, int] = {}
    for tok in re.findall(r"[\w#+.]+", (text or "").lower()):
        tok = tok.strip(".")
        if not tok or tok in _STOP:
            continue
        counts[tok] = counts.get(tok, 0) + 1
    for tok, n in counts.items():
        h = hashlib.md5(tok.encode("utf-8")).digest()
        idx = int.from_bytes(h[:4], "big") % dim
        sign = 1.0 if h[4] & 1 else -1.0
        vec[idx] += sign * (1.0 + math.log(n))
    norm = math.sqrt(sum(x * x for x in vec))
    return [x / norm for x in vec] if norm else vec


def _embed_remote(cfg: ProviderConfig, texts: list[str]) -> tuple[list[list[float]], int]:
    model = cfg.model_embedding
    if cfg.provider in ("azure_openai", "openai_compatible", "ollama"):
        if not model:
            raise AiError(_("No embedding model is configured."))
        client = _openai_client(cfg)
        resp = _openai_call(lambda: client.embeddings.create(model=model, input=texts))
        usage = getattr(resp, "usage", None)
        return [list(d.embedding) for d in resp.data], getattr(usage, "prompt_tokens", 0) or 0
    if cfg.provider == "gemini":
        if not model:
            raise AiError(_("No embedding model is configured."))
        base = (cfg.base_url or "https://generativelanguage.googleapis.com").rstrip("/")
        data = _post(f"{base}/v1beta/models/{model}:batchEmbedContents",
                     headers={"x-goog-api-key": cfg.api_key, "content-type": "application/json"},
                     payload={"requests": [{"model": f"models/{model}", "content": {"parts": [{"text": t}]}}
                                           for t in texts]})
        return [list(e.get("values", [])) for e in data.get("embeddings", [])], 0
    raise AiError(_("This provider has no embedding endpoint."))


def embed(texts: list[str], *, related=None) -> list[list[float]]:
    """One vector per text. Providers without embeddings (fake, anthropic) or failing ones use local vectors."""
    texts = [(t or "")[:8000] for t in texts]
    if not texts:
        return []
    for idx, cfg in enumerate(_configs()):
        if cfg.provider in ("fake", "anthropic"):
            return [local_embedding(t) for t in texts]
        started = time.monotonic()
        try:
            vectors, tokens = _embed_remote(cfg, texts)
            if len(vectors) != len(texts):
                raise AiError(_("The embedding service returned the wrong number of vectors."))
        except AiError as exc:
            _log_call(feature="embed", cfg=cfg, model=cfg.model_embedding, via_fallback=idx > 0, tokens_in=0,
                      tokens_out=0, latency_ms=(time.monotonic() - started) * 1000, outcome="error", error=str(exc),
                      related=related)
            continue
        _log_call(feature="embed", cfg=cfg, model=cfg.model_embedding, via_fallback=idx > 0, tokens_in=tokens,
                  tokens_out=0, latency_ms=(time.monotonic() - started) * 1000, outcome="ok", related=related)
        return vectors
    return [local_embedding(t) for t in texts]


def cosine(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


# ----------------------------------------------------------------------------------------- connection test
def test_connection(cfg, api_key: str | None = None) -> tuple[bool, str]:
    """Send a tiny JSON request to the given LlmConfig's provider (LLM-02). Does not save anything."""
    pc = config_from_llm(cfg, api_key=api_key) if not isinstance(cfg, ProviderConfig) else cfg
    if not pc.provider:
        return False, _("Choose a provider first.")
    if pc.provider not in ("fake", "ollama") and not pc.api_key:
        return False, _("Enter the API key.")
    if pc.provider == "azure_openai" and not pc.base_url:
        return False, _("Enter the endpoint URL.")
    model = pc.model_small or pc.model_large
    started = time.monotonic()
    try:
        text, _tin, _tout = _chat(pc, model or "fake", "You are a health check. Reply with JSON only.",
                                  'Reply with exactly {"ok": true}', feature="ping", variables={})
        parse_json(text)
    except AiError as exc:
        return False, _scrub(str(exc), pc)[:480]
    except Exception as exc:  # unexpected SDK/transport error
        return False, _scrub(f"{type(exc).__name__}: {exc}", pc)[:480]
    ms = int((time.monotonic() - started) * 1000)
    return True, _("Connected to %(provider)s (%(model)s) in %(ms)d ms.") % {
        "provider": pc.provider, "model": model or "-", "ms": ms}


test_connection.__test__ = False  # not a pytest test when imported into test modules
