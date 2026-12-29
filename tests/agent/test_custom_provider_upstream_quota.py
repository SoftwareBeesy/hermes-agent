"""An upstream account-quota refusal forwarded by the `custom` relay ends the turn naming the
limit instead of cascading to a provider that would answer the same way (D-079). Opt-in through
``provider_error_policy.upstream_quota_stops_fallback``.
"""
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import openai
import pytest

from agent.credential_pool import _parse_absolute_timestamp
from agent.error_classifier import FailoverReason, classify_api_error
from agent.turn_api_error import settle_unrecovered_error
from hermes_cli.config_defaults import DEFAULT_CONFIG

_RELAY_MESSAGE = (
    "You have reached your specified API usage limits. "
    "You will regain access on 2027-01-01 at 00:00 UTC."
)


def _relay_error(status=400, message=_RELAY_MESSAGE, code=None):
    detail = {"type": "invalid_request_error", "message": message}
    if code:
        detail["code"] = code
    body = {"type": "error", "error": detail}
    response = httpx.Response(
        status, json=body, request=httpx.Request("POST", "https://relay.invalid/v1/chat")
    )
    return openai.APIStatusError(message, response=response, body=body)


@pytest.fixture
def policy_on(monkeypatch):
    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly",
        lambda: {"provider_error_policy": {"upstream_quota_stops_fallback": True}},
    )


@pytest.fixture
def policy_off(monkeypatch):
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", dict)


def test_default_is_off():
    assert DEFAULT_CONFIG["provider_error_policy"]["upstream_quota_stops_fallback"] is False


def test_relay_quota_400_is_billing_terminal_with_reset(policy_on):
    verdict = classify_api_error(_relay_error(), provider="custom", model="relay-model")
    assert verdict.reason is FailoverReason.billing
    assert (verdict.retryable, verdict.should_fallback) == (False, False)
    assert verdict.error_context["upstream_quota"] is True
    assert verdict.error_context["reset_at"] == "2027-01-01T00:00:00Z"
    assert _parse_absolute_timestamp(verdict.error_context["reset_at"]) == 1798761600.0


def test_policy_off_keeps_builtin_format_error_fallback(policy_off):
    verdict = classify_api_error(_relay_error(), provider="custom", model="relay-model")
    assert verdict.reason is FailoverReason.format_error
    assert verdict.should_fallback is True
    assert "upstream_quota" not in verdict.error_context


def test_non_quota_400_keeps_builtin_fallback(policy_on):
    verdict = classify_api_error(
        _relay_error(400, "Unsupported parameter: 'max_tokens'"), provider="custom"
    )
    assert verdict.reason is FailoverReason.format_error
    assert verdict.should_fallback is True


@pytest.mark.parametrize(
    "message", ["rate limit exceeded", "Too many requests", "RESOURCE_EXHAUSTED", "throttled"]
)
def test_pure_rate_limit_is_never_upstream_quota(policy_on, message):
    verdict = classify_api_error(_relay_error(429, message), provider="custom")
    assert verdict.reason is not FailoverReason.billing
    assert "upstream_quota" not in verdict.error_context
    assert verdict.retryable is True


def test_quota_error_code_matches_without_the_relay_wording(policy_on):
    verdict = classify_api_error(
        _relay_error(403, "vendor refused", code="insufficient_quota"), provider="custom"
    )
    assert verdict.reason is FailoverReason.billing
    assert verdict.should_fallback is False
    assert verdict.error_context["upstream_quota"] is True
    assert "reset_at" not in verdict.error_context


def test_5xx_keeps_the_builtin_verdict(monkeypatch):
    error = _relay_error(500)
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", dict)
    base = classify_api_error(error, provider="custom")
    monkeypatch.setattr(
        "hermes_cli.config.load_config_readonly",
        lambda: {"provider_error_policy": {"upstream_quota_stops_fallback": True}},
    )
    hooked = classify_api_error(error, provider="custom")
    assert (hooked.reason, hooked.retryable, hooked.should_fallback) == (
        base.reason, base.retryable, base.should_fallback
    )
    assert "upstream_quota" not in hooked.error_context


def test_missing_config_keeps_builtin_fallback(monkeypatch):
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: None)
    verdict = classify_api_error(_relay_error(), provider="custom")
    assert verdict.reason is FailoverReason.format_error
    assert "upstream_quota" not in verdict.error_context


class _Agent:
    log_prefix = ""
    verbose = False
    provider = "custom"
    _fallback_chain = [object()]
    _fallback_index = 0
    _credential_pool = None

    def __init__(self):
        self.activated = []

    def _has_pending_fallback(self):
        return True

    def _try_activate_fallback(self, **kwargs):
        self.activated.append(True)
        return True

    def _summarize_api_error(self, error):
        return str(error)

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def _settle(agent, error, status_code=400, retry_count=0, max_retries=3):
    classified = classify_api_error(error, provider="custom")
    retry = SimpleNamespace(provider_stale_refresh_attempted=False, primary_recovery_attempted=False)
    with patch("agent.conversation_loop._credential_refresh_profile", lambda a: None):
        return settle_unrecovered_error(
            agent,
            api_error=error,
            classified=classified,
            _retry=retry,
            status_code=status_code,
            error_msg=str(error),
            is_context_length_error=False,
            is_rate_limited=False,
            _is_zai_coding_overload=False,
            _provider="custom",
            _base="https://relay.invalid/v1",
            _model="relay-model",
            messages=[],
            api_messages=[],
            api_kwargs={},
            active_system_prompt="",
            conversation_history=None,
            approx_tokens=10,
            retry_count=retry_count,
            max_retries=max_retries,
            compression_attempts=0,
            api_call_count=1,
            error_context=classified.error_context,
        )


def _connection_refused():
    return openai.APIConnectionError(
        request=httpx.Request("POST", "https://relay.invalid/v1/chat")
    )


def _server_error_500():
    message = "Internal server error"
    body = {"error": {"message": message, "type": "server_error"}}
    response = httpx.Response(
        500, json=body, request=httpx.Request("POST", "https://relay.invalid/v1/chat")
    )
    return openai.APIStatusError(message, response=response, body=body)


def test_quota_turn_is_terminal_without_cascading(policy_on):
    agent = _Agent()
    verdict = _settle(agent, _relay_error())
    assert verdict.action == "return"
    assert verdict.result["failure_reason"] == FailoverReason.billing.value
    assert verdict.result["failure_retryable"] is False
    assert "Billing or credits exhausted" in verdict.result["final_response"]
    assert _RELAY_MESSAGE in verdict.result["error"]
    assert agent.activated == []


def test_connection_refused_keeps_builtin_verdict(policy_on):
    """A relay that drops the connection is a transient outage, not an exhausted account."""
    verdict = classify_api_error(_connection_refused(), provider="custom")
    assert verdict.reason is FailoverReason.timeout
    assert verdict.retryable is True
    assert verdict.should_fallback is False
    assert "upstream_quota" not in verdict.error_context


def test_5xx_settle_level_activates_fallback(policy_on):
    """Retries exhausted on a 500: the built-in verdict still cascades to the fallback chain."""
    agent = _Agent()
    verdict = _settle(agent, _server_error_500(), status_code=500, retry_count=3, max_retries=3)
    assert agent.activated == [True]
    assert verdict.action == "break"


def test_connection_refused_settle_level_activates_fallback(policy_on):
    """Retries exhausted on a dropped relay connection: fallback is activated, not a quota wall."""
    agent = _Agent()
    verdict = _settle(agent, _connection_refused(), status_code=None, retry_count=3, max_retries=3)
    assert agent.activated == [True]
    assert verdict.action == "break"
