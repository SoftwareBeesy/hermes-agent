"""Custom / Ollama (local) provider profile: any endpoint registered as
provider="custom" (Ollama, vLLM, llama.cpp, GLM-5.2 on ARK, …)."""

import re
from typing import Any
from urllib.parse import urlparse

from agent.reasoning_effort import OPENAI_COMPAT_WIRE_EFFORTS, clamp_effort
from providers import register_provider
from providers.base import ProviderProfile
from utils import base_url_host_matches


def _looks_like_ollama_endpoint(base_url: str | None) -> bool:
    """True only for explicit Ollama signatures (port 11434 or an ``ollama`` host label).
    ``think`` is Ollama-native; strict hosts (Mistral, Groq) 422 on it, and
    arbitrary localhost may be llama.cpp / vLLM / LM Studio."""
    raw = (base_url or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw if "://" in raw else f"//{raw}")
    try:  # urlparse raises ValueError on malformed ports ("host:99999"); treat as not-Ollama.
        if parsed.port == 11434:
            return True
    except ValueError:
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    return bool(host) and (host == "ollama.com" or host.endswith(".ollama.com") or "ollama" in host.split("."))


def _always_thinks(model: str | None) -> bool:
    """Models that reject ``reasoning_effort: "none"`` (MiniMax-M4 / M3.1-Flash via any OpenAI-compatible host)."""
    return str(model or "").strip().lower().rsplit("/", 1)[-1] in {"minimax-m4", "minimax-m3.1-flash"}


# A relay forwards its upstream account's own quota refusal (OpenAI-style: HTTP 400 "You have
# reached your specified API usage limits ... regain access on ..."), which no fallback provider
# can fix: the account behind the relay is out (D-079). Opt-in so the built-in verdicts stay
# unchanged for every other custom endpoint.
_UPSTREAM_QUOTA_MESSAGE_PATTERNS = (
    "you have reached your specified api usage limits",
    "regain access on",
    "exceeded your current quota",
    "insufficient quota",
)
_UPSTREAM_QUOTA_CODE_PATTERNS = (
    "insufficient_quota",
    "organization_usage_limit_exceeded",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "credit_balance_exhausted",
)
_QUOTA_LIMIT_NOUNS = ("spending limit", "monthly limit", "usage limit")
_QUOTA_LIMIT_VERBS = ("reached", "exceeded", "hit")
_RATE_LIMIT_ONLY_PATTERNS = ("rate limit", "too many requests", "resource_exhausted", "throttled")
_UPSTREAM_QUOTA_STATUSES = frozenset({400, 402, 403, 429})
_UPSTREAM_QUOTA_RESET_RE = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})(?:[T ](?:at\s+)?(\d{2}):(\d{2})(?::(\d{2}))?)?",
    re.IGNORECASE,
)


def _upstream_quota_stops_fallback() -> bool:
    """``provider_error_policy.upstream_quota_stops_fallback``; fail closed to the built-in verdict."""
    try:
        from hermes_cli.config import load_config_readonly

        policy = (load_config_readonly() or {}).get("provider_error_policy")
        return bool(isinstance(policy, dict) and policy.get("upstream_quota_stops_fallback"))
    except Exception:
        return False


def _upstream_quota_reset_at(message: str) -> str | None:
    """ISO-8601 UTC reset from the refusal's own words ("... regain access on 2027-01-01 at 00:00 UTC")."""
    match = _UPSTREAM_QUOTA_RESET_RE.search(message or "")
    if not match:
        return None
    year, month, day, hour, minute, second = match.groups()
    from datetime import UTC, datetime

    try:
        stamp = datetime(
            int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0),
            tzinfo=UTC,
        )
    except ValueError:
        return None
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def _upstream_quota_signature(message: str, error_code: str) -> bool:
    """Text/code proof of an exhausted account, never a pure transient rate limit."""
    text = f"{message or ''} {error_code or ''}".lower()
    if any(p in text for p in _UPSTREAM_QUOTA_MESSAGE_PATTERNS + _UPSTREAM_QUOTA_CODE_PATTERNS):
        return True
    if any(p in text for p in _RATE_LIMIT_ONLY_PATTERNS):
        return False
    return (any(noun in text for noun in _QUOTA_LIMIT_NOUNS)
            and any(verb in text for verb in _QUOTA_LIMIT_VERBS))


def _classify_relay_error(error, *, status_code, error_code: str = "", message: str = "",
                          body: Any = None, model: str | None = None, **_):
    """An upstream account-quota refusal through the custom relay is a terminal billing wall.

    ``should_fallback=False`` keeps the turn from cascading to a provider that would answer the
    same way; ``reset_at`` (when the refusal names one) rides the error context so the terminal
    copy and the fallback cooldown can name when the account reopens. Opt-in via
    ``provider_error_policy.upstream_quota_stops_fallback`` (default off)."""
    if status_code not in _UPSTREAM_QUOTA_STATUSES or not _upstream_quota_stops_fallback():
        return None
    if not _upstream_quota_signature(message, error_code):
        return None
    context: dict[str, Any] = {"upstream_quota": True}
    reset_at = _upstream_quota_reset_at(message)
    if reset_at:
        context["reset_at"] = reset_at
    return {
        "reason": "billing",
        "retryable": False,
        "should_fallback": False,
        "error_context": context,
    }


class CustomProfile(ProviderProfile):
    """Custom/Ollama local provider — think=false and num_ctx support."""

    def supported_reasoning_efforts(self, model: str | None) -> tuple[str, ...]:
        """The OpenAI-compat wire set, mirroring this profile's own chat-completions clamp.

        Without this declaration the Responses transport clamps onto the OpenAI
        per-model ladder (``codex_supported_efforts``), where ``max`` is gpt-5.6-only —
        so a custom relay's model had a configured ``max`` silently demoted to
        ``xhigh`` while the same provider over chat-completions forwarded ``max``
        unchanged (#114249). A custom endpoint's vocabulary is undiscoverable, so
        the widest OpenAI-compat set is the honest ceiling; ``ultra`` still clamps
        to ``max`` via the shared ``clamp_effort`` policy.
        """
        return OPENAI_COMPAT_WIRE_EFFORTS

    def default_reasoning_config(self, model: str | None = None) -> dict | None:
        """Unset ``agent.reasoning_effort`` → ``medium``, as on the Nous / OpenRouter profiles.

        Leaving the field off lets the endpoint's own default apply, and for a hosted reasoning
        model that default can be its ceiling: kimi-k3 behind an OpenAI-compatible relay defaults
        to ``max`` — 3x the reasoning tokens and ~3x the latency of medium. The agent skips this
        default for models the catalog marks non-reasoning (``agent.reasoning_params``).
        """
        return {"enabled": True, "effort": "medium"}

    def build_api_kwargs_extras(
        self, *, reasoning_config: dict | None = None, ollama_num_ctx: int | None = None, **ctx: Any
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        extra_body: dict[str, Any] = {}
        top_level: dict[str, Any] = {}
        if ollama_num_ctx:
            extra_body["options"] = {"num_ctx": ollama_num_ctx}
        # disabled -> top-level reasoning_effort="none" (Ollama's /v1 ignores
        # extra_body.think) plus think=False only on Ollama URLs; enabled+effort ->
        # top-level reasoning_effort clamped to the OpenAI-compat wire (GLM/ARK,
        # vLLM and SGLang all top out at "max"; "ultra" verbatim 400s); None ->
        # omit so the server default applies (auxiliary calls without an effort, and
        # the main loop after the route rejected the reasoning field — an unset main
        # effort arrives here already filled by default_reasoning_config). Never emit
        # think=True (Ollama-only flag).
        if reasoning_config and isinstance(reasoning_config, dict):
            effort = (reasoning_config.get("effort") or "").strip().lower()
            if effort == "none" or reasoning_config.get("enabled", True) is False:
                # See #14820. MiniMax-M4 / M3.1-Flash always think and 400 on "none", so they get the lowest level.
                top_level["reasoning_effort"] = "low" if _always_thinks(ctx.get("model")) else "none"
                if _looks_like_ollama_endpoint(ctx.get("base_url")):
                    extra_body["think"] = False
            elif effort and base_url_host_matches(str(ctx.get("base_url") or ""), "api.groq.com"):
                # Groq's OpenAI-compatible wire accepts top-level reasoning_effort only as
                # "none" / "default"; any graded level ("medium", "high") 400s (#75089).
                top_level["reasoning_effort"] = "default"
            elif effort:
                top_level["reasoning_effort"] = clamp_effort(effort, OPENAI_COMPAT_WIRE_EFFORTS)
        return extra_body, top_level

    def fetch_models(
        self, *, api_key: str | None = None, base_url: str | None = None, timeout: float = 8.0
    ) -> list[str] | None:
        """base_url is user-configured; fetch only if set."""
        if not (base_url or self.base_url):
            return None
        return super().fetch_models(api_key=api_key, base_url=base_url, timeout=timeout)


custom = CustomProfile(
    name="custom", aliases=("ollama", "local", "vllm", "llamacpp", "llama.cpp", "llama-cpp"),
    env_vars=(),  # No fixed key — custom endpoint
    base_url="",  # User-configured
    # An arbitrary client ceiling can exceed a local server's actual output limit.
    # The endpoint owns its generation default.
    relay_aware_catalog=True,  # _custom_catalog lists the configured endpoint itself
    classify_api_error=_classify_relay_error,
)

register_provider(custom)
