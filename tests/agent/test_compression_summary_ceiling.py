"""The summary handed back to callers never exceeds the summary-token ceiling.

The model chooses the content, so a chatty summary can still arrive three times
over budget. The cap must be deterministic, keep the mechanically-built tail
blocks (anchor index, verbatim user messages, recovery footer) whole, and leave
an under-ceiling summary byte-for-byte untouched.
"""

from unittest.mock import patch

from agent.context_compressor import (
    ContextCompressor,
    _LEAN_ANCHOR_HEADING,
    _LEAN_RECOVERY_HEADING,
    _LEAN_USER_MESSAGES_HEADING,
    _SUMMARY_TOKENS_CEILING,
    _skill_pruned_marker,
)
from agent.model_metadata import estimate_tokens_rough


def _mk_compressor(**overrides):
    kwargs = dict(
        model="test/model",
        threshold_percent=0.85,
        protect_first_n=2,
        protect_last_n=2,
        quiet_mode=True,
        tail_mode="lean",
    )
    kwargs.update(overrides)
    with patch("agent.context_compressor.get_model_context_length", return_value=100_000):
        compressor = ContextCompressor(**kwargs)
        _ = compressor.context_length
    compressor._session_id = "sess-summary-ceiling"
    return compressor


def _turns():
    return [
        {"role": "user", "content": "Please fix PR #12345 in agent/foo.py"},
        {"role": "assistant", "content": "Editing agent/foo.py now."},
        {"role": "tool", "tool_call_id": "tc1", "tool_name": "terminal", "content": "ok"},
    ]


def test_under_ceiling_summary_is_unchanged_byte_for_byte():
    compressor = _mk_compressor(tail_mode="legacy")
    model_text = (
        "## Historical Task Snapshot\n"
        "None. This session contains no user-authored turns.\n\n"
        "## Goal\nKeep this summary exactly as written.\n"
    )
    turns = [
        {"role": "assistant", "content": "working"},
        {"role": "tool", "tool_call_id": "tc1", "tool_name": "terminal", "content": "ok"},
    ]
    with patch.object(compressor, "_call_summary_llm", return_value=model_text):
        summary = compressor._generate_summary(turns)
    assert summary == compressor._with_summary_prefix(model_text)


def test_oversized_summary_keeps_head_tail_and_deterministic_blocks():
    compressor = _mk_compressor()
    head_marker = "HEAD-INTACT: the oldest surviving detail."
    tail_marker = "TAIL-INTACT: the newest surviving detail."
    model_text = f"{head_marker}\n## Goal\nFix PR #12345.\n" + ("A" * 120_000) + f"\n{tail_marker}\n"
    with patch.object(compressor, "_call_summary_llm", return_value=model_text):
        summary = compressor._generate_summary(_turns())

    assert estimate_tokens_rough(summary) <= _SUMMARY_TOKENS_CEILING
    assert head_marker in summary
    assert tail_marker in summary
    assert "chars omitted" in summary
    assert _LEAN_ANCHOR_HEADING in summary
    assert _LEAN_USER_MESSAGES_HEADING in summary
    assert _LEAN_RECOVERY_HEADING in summary
    assert "PR #12345" in summary
    assert "Please fix PR #12345 in agent/foo.py" in summary
    assert "session_search(query=" in summary


def test_non_ascii_summary_is_budgeted_by_estimated_tokens():
    compressor = _mk_compressor()
    head_marker = "HEAD-漢字-INTACT"
    tail_marker = "TAIL-漢字-INTACT"
    model_text = f"{head_marker}\n## Goal\nFix PR #12345.\n" + ("漢" * 25_000) + f"\n{tail_marker}\n"
    with patch.object(compressor, "_call_summary_llm", return_value=model_text):
        summary = compressor._generate_summary(_turns())

    assert estimate_tokens_rough(summary) <= _SUMMARY_TOKENS_CEILING
    assert head_marker in summary
    assert tail_marker in summary


def test_pruned_skill_marker_survives_the_cut():
    compressor = _mk_compressor()
    marker = _skill_pruned_marker("giant-skill")
    model_text = "## Goal\nFix it.\n" + ("B" * 60_000) + f"\n{marker}\n" + ("C" * 60_000)
    with patch.object(compressor, "_call_summary_llm", return_value=model_text):
        summary = compressor._generate_summary(_turns())

    assert estimate_tokens_rough(summary) <= _SUMMARY_TOKENS_CEILING
    assert marker in summary
