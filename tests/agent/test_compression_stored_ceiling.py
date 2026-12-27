"""The summary ceiling binds the whole stored handoff line, not just the model text.

Three layouts put bytes outside the pre-assembly cut: a protected tail that overflows on its own,
the preserved live-request block after ``_SUMMARY_END_MARKER``, and the restatement that
``_reappend_inflight_user_task`` merges onto the carrier. ``cap_stored_summary`` is the single
funnel that prices prefix + summary + tail + marker + preserved block together.
"""

import copy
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
    from agent.context_compressor_tail import (
        _MIN_HANDOFF_BODY_TOKENS,
        _parts_text_tokens,
        cap_stored_summaries,
        cap_stored_summary,
        cap_stored_summary_parts,
    )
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

    def cap_stored_summary_parts(parts: list, token_limit: int, *, log=None) -> bool:
        for part in parts:
            if (
                isinstance(part, dict) and part.get("type") == "text"
                and isinstance(part.get("text"), str) and _SUMMARY_END_MARKER in part["text"]
            ):
                original = part["text"]
                capped, _meta = cap_stored_summary(original, token_limit, prefix_tokens=PREFIX_TOKENS)
                part["text"] = capped
                return capped != original
        return False

    def _parts_text_tokens(parts: list) -> int:
        return estimate_tokens_rough(
            "".join(p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str))
        )

    def cap_stored_summaries(messages: list[dict], token_limit: int, log=None) -> None:
        for msg in messages:
            content = msg.get("content")
            if not msg.get(COMPRESSED_SUMMARY_METADATA_KEY):
                continue
            if isinstance(content, list):
                cap_stored_summary_parts(content, token_limit, log=log)
                continue
            if not isinstance(content, str):
                continue
            capped, _meta = cap_stored_summary(content, token_limit, prefix_tokens=PREFIX_TOKENS)
            msg["content"] = capped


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


def test_list_content_carrier_caps_marker_part():
    handoff = SUMMARY_PREFIX + "\n## Goal\n" + ("G" * (14_000 * 4))
    marker_part = {"type": "text", "text": handoff + "\n\n" + _SUMMARY_END_MARKER}
    live_part = {"type": "text", "text": "LIVE-REQUEST " + ("L" * (5_000 * 4))}
    image_part = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}
    image_copy = copy.deepcopy(image_part)
    parts = [marker_part, live_part, image_part]

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING)

    assert rewrote is True
    assert _SUMMARY_END_MARKER in parts[0]["text"]  # the marker survives
    assert parts[1] == live_part  # every other part is byte for byte
    assert parts[2] == image_copy
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING


def test_list_target_is_prefixed_handoff_not_quoting_part():
    cited = {"type": "text", "text": "earlier note quoting " + _SUMMARY_END_MARKER + " in prose"}
    cited_copy = copy.deepcopy(cited)
    handoff = SUMMARY_PREFIX + "\n## Goal\n" + ("H" * (14_000 * 4))
    marker_part = {"type": "text", "text": handoff + "\n\n" + _SUMMARY_END_MARKER}
    live_part = {"type": "text", "text": "LIVE " + ("L" * (1_000 * 4))}
    parts = [cited, live_part, marker_part]

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING)

    assert rewrote is True
    assert parts[0] == cited_copy  # the quoting part is not the target, stays byte for byte
    assert _SUMMARY_END_MARKER in parts[2]["text"]
    assert parts[1] == live_part
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING


def test_budget_band_never_exceeds_ceiling():
    body = "## Goal\n" + ("B" * (2_000 * 4))
    preserved = "LIVE-REQUEST " + ("Q" * (9_400 * 4))
    content = _stored(body, preserved)

    capped, meta = _cap(content)

    # 9,400 tok of live request still leaves room: the ceiling owns the line, the floor does not fire.
    assert meta["motivo"] == "corpo", meta
    assert meta["piso_aplicado"] is False, meta
    assert meta["depois_tok"] <= _SUMMARY_TOKENS_CEILING, meta
    assert estimate_tokens_rough(capped) <= _SUMMARY_TOKENS_CEILING, meta
    _, _, rest = capped.partition(_SUMMARY_END_MARKER)
    assert rest == "\n\n" + preserved  # the live request survives byte for byte


def test_budget_band_preserved_block_floor():
    body = "## Goal\n" + ("B" * (2_000 * 4))
    preserved = "LIVE-REQUEST " + ("Q" * (10_500 * 4))
    content = _stored(body, preserved)

    capped, meta = _cap(content)

    # 10,500 tok of live request alone overshoots: the only case allowed over the ceiling.
    assert meta["motivo"] == "bloco_preservado", meta
    assert meta["piso_aplicado"] is True
    assert meta["handoff_tok"] >= _MIN_HANDOFF_BODY_TOKENS
    assert estimate_tokens_rough(capped) > _SUMMARY_TOKENS_CEILING
    _, _, rest = capped.partition(_SUMMARY_END_MARKER)
    assert rest == "\n\n" + preserved  # the live request survives byte for byte


def test_marker_prefix_inside_prose_is_cut():
    body = "## Goal\n" + ("X" * 30_000) + "[SKILL_PRUNED: citado-no-meio-do-texto]" + ("Y" * 30_000)
    content = _stored(body)
    assert estimate_tokens_rough(content) > _SUMMARY_TOKENS_CEILING

    capped, meta = _cap(content)

    assert estimate_tokens_rough(capped) <= _SUMMARY_TOKENS_CEILING, meta
    assert meta["motivo"] == "corpo", meta
    assert "[SKILL_PRUNED: citado-no-meio-do-texto]" not in capped  # prose quote got elided


def test_long_skill_marker_line_survives():
    long_marker = _skill_pruned_marker("s" * 64)
    assert len(long_marker) > 115  # past ELISION_MARKER_MAX_LEN: size alone would drop it
    body = "## Goal\n" + ("X" * 30_000) + "\n" + long_marker + "\n" + ("Y" * 30_000)
    content = _stored(body)

    capped, meta = _cap(content)

    assert capped.count(long_marker) == 1  # the whole marker line survives, not a prefix cut
    assert capped.count(_SUMMARY_END_MARKER) == 1
    assert meta["marcadores_preservados"] is True
    assert estimate_tokens_rough(capped) <= _SUMMARY_TOKENS_CEILING, meta
    assert meta["motivo"] == "corpo", meta


def test_end_to_end_finalize_caps_carrier(caplog):
    handoff = SUMMARY_PREFIX + "\n## Goal\n" + ("E" * (14_000 * 4))
    marker_part = {"type": "text", "text": handoff + "\n\n" + _SUMMARY_END_MARKER}
    live_part = {"type": "text", "text": "LIVE-REQUEST " + ("L" * (5_000 * 4))}
    carrier = {
        "role": "user",
        "content": [marker_part, live_part],
        COMPRESSED_SUMMARY_METADATA_KEY: True,
    }
    compressor = _mk_compressor()
    caplog.set_level(logging.INFO, logger="agent.context_compressor")

    out = compressor._finalize_compressed([carrier], [], 1, False)

    row = next(m for m in out if m.get(COMPRESSED_SUMMARY_METADATA_KEY))
    parts = row["content"]
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING  # (a) the whole line fits
    marker_text = next(p["text"] for p in parts if _SUMMARY_END_MARKER in p.get("text", ""))
    assert marker_text.startswith(SUMMARY_PREFIX)  # (b) the handoff still leads
    assert live_part in parts  # the live request part is byte for byte
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("summary ceiling:")]
    assert lines, "expected a summary ceiling log line"
    assert "motivo=" in lines[0] and "layout=lista" in lines[0]  # (c) measured reason + list layout
    print(lines[0])
