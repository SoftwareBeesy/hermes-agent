"""The summary ceiling binds the whole stored handoff line, not just the model text.

Three layouts put bytes outside the pre-assembly cut: a protected tail that overflows on its own,
the preserved live-request block after ``_SUMMARY_END_MARKER``, and the restatement that
``_reappend_inflight_user_task`` merges onto the carrier. ``cap_stored_summary`` is the single
funnel that prices prefix + summary + tail + marker + preserved block together.
"""

import logging

from unittest.mock import patch

from agent.context_compressor import (
    COMPRESSED_SUMMARY_METADATA_KEY,
    ContextCompressor,
    SKILL_PRUNED_MARKER_PREFIX,
    SUMMARY_PREFIX,
    _SUMMARY_TOKENS_CEILING,
    _skill_pruned_marker,
)
from agent.model_metadata import estimate_tokens_rough
from session_rules.turns import _SUMMARY_END_MARKER

PREFIX_TOKENS = estimate_tokens_rough(SUMMARY_PREFIX)

try:
    from agent.context_compressor_tail import _MIN_HANDOFF_BODY_TOKENS, cap_stored_summary
except ImportError:  # base tree red proof: the ceiling used to run on the summary string only
    from agent.context_compressor_tail import cap_summary_to_ceiling

    _MIN_HANDOFF_BODY_TOKENS = 1_200

    def cap_stored_summary(content: str, token_limit: int, *, prefix_tokens: int) -> tuple[str, dict]:
        import re

        antes = estimate_tokens_rough(content)
        capped = cap_summary_to_ceiling(content, token_limit)
        head, _, rest = capped.partition(_SUMMARY_END_MARKER)
        marker_re = re.compile(re.escape(SKILL_PRUNED_MARKER_PREFIX) + r"[^\]]*\]")
        return capped, {
            "antes_tok": antes,
            "depois_tok": estimate_tokens_rough(capped),
            "handoff_tok": estimate_tokens_rough(head),
            "resto_tok": estimate_tokens_rough(rest),
            "motivo": "corpo",
            "marcadores_preservados": all(
                capped.count(m) >= content.count(m) for m in set(marker_re.findall(content))
            ),
            "piso_aplicado": False,
        }


def _cap(content: str) -> tuple[str, dict]:
    return cap_stored_summary(content, _SUMMARY_TOKENS_CEILING, prefix_tokens=PREFIX_TOKENS)


def _stored(body: str, preserved: str = "") -> str:
    content = f"{SUMMARY_PREFIX}\n{body}\n\n{_SUMMARY_END_MARKER}"
    return content if not preserved else f"{content}\n\n{preserved}"


def _mk_compressor(**overrides):
    kwargs = dict(
        model="test/model",
        threshold_percent=0.85,
        protect_first_n=2,
        protect_last_n=2,
        quiet_mode=False,
        tail_mode="lean",
    )
    kwargs.update(overrides)
    with patch("agent.context_compressor.get_model_context_length", return_value=100_000):
        compressor = ContextCompressor(**kwargs)
        _ = compressor.context_length
    compressor._session_id = "sess-stored-ceiling"
    return compressor


def test_protected_tail_over_budget_is_cut():
    body = "## Goal\nKeep the model text cursor-short.\n" + ("B" * 31_000)
    interior = "SKILL-SAFETY-INTERIOR " + ("S" * 107_000)
    content = _stored(f"{body}\n\n## Skill Safety Rule\n{interior}")

    assert estimate_tokens_rough(content) > _SUMMARY_TOKENS_CEILING
    capped, meta = _cap(content)

    assert estimate_tokens_rough(capped) <= _SUMMARY_TOKENS_CEILING, meta
    assert "## Skill Safety Rule" in capped
    assert meta["motivo"] == "cauda_protegida"
    assert meta["piso_aplicado"] is False


def test_stored_line_capped_including_preserved_block():
    body = "## Goal\n" + ("H" * (8_400 * 4))
    preserved = "LIVE-REQUEST " + ("R" * (28_700 * 4))
    content = _stored(body, preserved)

    capped, meta = _cap(content)
    _, _, rest = capped.partition(_SUMMARY_END_MARKER)

    assert meta["motivo"] == "bloco_preservado", meta
    assert meta["piso_aplicado"] is True
    assert meta["handoff_tok"] <= _SUMMARY_TOKENS_CEILING, meta
    assert rest == "\n\n" + preserved  # the live request survives byte for byte
    assert _MIN_HANDOFF_BODY_TOKENS <= meta["handoff_tok"]


def test_markers_survive():
    a, b = _skill_pruned_marker("a"), _skill_pruned_marker("b")
    body = f"## Goal\n{a}\n" + ("M" * 30_000) + f"\n{b}\n" + ("N" * 30_000)
    content = _stored(body)

    capped, meta = _cap(content)

    assert capped.count(a) == 1
    assert capped.count(b) == 1
    assert capped.count(_SUMMARY_END_MARKER) == 1
    assert meta["marcadores_preservados"] is True


def test_idempotent():
    body = "## Goal\n" + ("I" * 60_000) + "\n\n## Skill Safety Rule\n" + ("J" * 60_000)
    content = _stored(body)

    once, _ = _cap(content)
    twice, _ = _cap(once)

    assert twice == once


def test_end_to_end_finalize_caps_carrier(caplog):
    body = "## Goal\n" + ("E" * (9_000 * 4))
    preserved = "LIVE-REQUEST " + ("L" * (30_000 * 4))
    carrier = {
        "role": "user",
        "content": _stored(body, preserved),
        COMPRESSED_SUMMARY_METADATA_KEY: True,
    }
    compressor = _mk_compressor()
    caplog.set_level(logging.INFO, logger="agent.context_compressor")

    out = compressor._finalize_compressed([carrier], [], 1, False)

    row = next(m for m in out if m.get(COMPRESSED_SUMMARY_METADATA_KEY))
    handoff, _, rest = row["content"].partition(_SUMMARY_END_MARKER)
    assert estimate_tokens_rough(handoff) <= _SUMMARY_TOKENS_CEILING
    assert rest == "\n\n" + preserved
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("summary ceiling:")]
    assert lines, "expected a summary ceiling log line"
    print(lines[0])
