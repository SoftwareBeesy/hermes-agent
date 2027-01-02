"""The summary ceiling binds the whole stored handoff line, not just the model text.

Three layouts put bytes outside the pre-assembly cut: a protected tail that overflows on its own,
the preserved live-request block after ``_SUMMARY_END_MARKER``, and the restatement that
``_reappend_inflight_user_task`` merges onto the carrier. ``cap_stored_summary`` is the single
funnel that prices lead + summary + tail + marker + preserved block together.

``_merge_summary_into_tail_row`` folds the summary into a live tail row two ways: prepended
(``force_user_leading``, prefix first) or appended after the merged-context delimiter (the folded
tail row). ``cap_stored_summary_parts`` must cut the real handoff part in both, never a part that
only quotes the end marker in prose, and the ceiling — not a recut that drives the budget under the
fixed lead — decides ``bloco_preservado``.
"""

import copy
import logging

import pytest

from unittest.mock import patch

from agent.context_compressor import (
    COMPRESSED_SUMMARY_METADATA_KEY,
    ContextCompressor,
    SKILL_PRUNED_MARKER_PREFIX,
    SUMMARY_PREFIX,
    _SUMMARY_TOKENS_CEILING,
    _skill_pruned_marker,
)
from agent.compaction.summary_ceiling import (
    _MIN_HANDOFF_BODY_TOKENS,
    _parts_text_tokens,
    _stored_handoff_parts,
    cap_stored_summaries,
    cap_stored_summary,
    cap_stored_summary_parts,
)
from agent.model_metadata import estimate_tokens_rough
from session_rules.turns import (
    _MERGED_PRIOR_CONTEXT_HEADER,
    _MERGED_SUMMARY_DELIMITER,
    _SUMMARY_END_MARKER,
)


def _cap(content: str) -> tuple[str, dict]:
    return cap_stored_summary(content, _SUMMARY_TOKENS_CEILING)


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
    compressor._summary_has_user_turn = False
    return compressor


def _merged_parts(
    body: str, *, force_user_leading: bool, prior_parts: tuple = (), with_image: bool = True,
) -> list:
    """Build the real carrier ``content`` list through ``_merge_summary_into_tail_row``."""
    compressor = _mk_compressor()
    parts: list = list(prior_parts)
    if with_image:
        parts.append({"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}})
    msg = {"role": "user", "content": parts}
    compressor._merge_summary_into_tail_row(
        msg, f"{SUMMARY_PREFIX}\n{body}", "user", force_user_leading,
    )
    return msg["content"]


def _log_collector():
    records: list[str] = []

    def log(fmt, *args):
        records.append(fmt % args if args else fmt)

    return records, log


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


# ── real-merge layouts: the target part is the handoff, in both shapes ──────────────────────────


def test_force_layout_cuts_leading_handoff_not_cited_part():
    body = "## Goal\n" + ("H" * (14_000 * 4))
    cited = {"type": "text", "text": "earlier note quoting " + _SUMMARY_END_MARKER + " in prose"}
    cited_copy = copy.deepcopy(cited)
    parts = _merged_parts(body, force_user_leading=True, prior_parts=(cited,))

    assert parts[0]["text"].startswith(SUMMARY_PREFIX)  # the summary leads the row
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING)

    assert rewrote is True
    assert parts[0]["text"].startswith(SUMMARY_PREFIX)
    assert _SUMMARY_END_MARKER in parts[0]["text"]
    assert parts[1] == cited_copy  # the citing part is not the target, stays byte for byte
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING


def test_else_layout_cuts_delimiter_suffix_not_cited_part():
    body = "## Goal\n" + ("H" * (14_000 * 4))
    cited = {"type": "text", "text": "earlier note quoting " + _SUMMARY_END_MARKER + " in prose"}
    cited_copy = copy.deepcopy(cited)
    parts = _merged_parts(body, force_user_leading=False, prior_parts=(cited,))
    suffix = parts[-1]["text"]

    assert suffix.startswith("\n\n" + _MERGED_SUMMARY_DELIMITER)  # the folded tail row
    assert _SUMMARY_END_MARKER in suffix
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING)

    assert rewrote is True
    assert parts[1] == cited_copy  # the citing part is not the target
    assert parts[-1]["text"].startswith("\n\n" + _MERGED_SUMMARY_DELIMITER)  # delimiter survives
    assert parts[-1]["text"].startswith(
        "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n" + SUMMARY_PREFIX
    )  # the fixed lead keeps its prefix after the delimiter
    assert _SUMMARY_END_MARKER in parts[-1]["text"]
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING


def test_else_layout_targets_newest_handoff_part():
    old = SUMMARY_PREFIX + "\n## Goal\n" + ("O" * (2_000 * 4)) + "\n\n" + _SUMMARY_END_MARKER
    old_part = {"type": "text", "text": old}
    old_copy = copy.deepcopy(old_part)
    parts = _merged_parts(
        "## Goal\n" + ("H" * (12_000 * 4)), force_user_leading=False, prior_parts=(old_part,),
    )
    suffix_before = parts[-1]["text"]

    assert parts[1] == old_copy  # older handoff sits right after the merged-context header

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING)

    assert rewrote is True
    assert parts[1] == old_copy  # the older handoff is byte for byte
    assert parts[-1]["text"] != suffix_before  # the newest handoff was the one cut
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING


def test_marker_in_prose_only_is_not_a_target():
    prose = {"type": "text", "text": "a note that mentions " + _SUMMARY_END_MARKER + " mid sentence"}
    prose_copy = copy.deepcopy(prose)
    parts = [prose]
    records, log = _log_collector()

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    assert rewrote is False
    assert parts[0] == prose_copy
    assert any("alvo_nao_reconhecido" in line for line in records)


# ── ceiling owns the line; only the fixed lead forces ``bloco_preservado`` ──────────────────────


def test_body_cut_to_fit_when_fixed_lead_fits():
    body = "## Goal\n" + ("H" * (14_000 * 4))
    live = {"type": "text", "text": "LIVE-REQUEST " + ("L" * (1_000 * 4))}
    parts = _merged_parts(body, force_user_leading=True, prior_parts=(live,))
    records, log = _log_collector()

    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING  # the body alone overshoots

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    # The fixed lead (prefix + marker) fits, so the ceiling owns the body: cut it, do not fabricate a
    # preserved block from a recut that would drive the budget under the fixed lead.
    assert rewrote is True
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING
    assert not any("bloco_preservado" in line for line in records)


def test_marker_part_at_ceiling_needs_no_cut():
    target = SUMMARY_PREFIX + "\n\n" + _SUMMARY_END_MARKER  # empty body
    fixo_part = estimate_tokens_rough(target)
    other_tokens = _SUMMARY_TOKENS_CEILING - fixo_part  # outros + fixo_part == ceiling
    parts = [
        {"type": "text", "text": target},
        {"type": "text", "text": "L" * (other_tokens * 4)},
    ]
    records, log = _log_collector()

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    assert rewrote is False  # nothing to cut: the empty body already fits
    assert parts[0]["text"] == target
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING
    assert not any("bloco_preservado" in line for line in records)


def test_bloco_preservado_only_when_fixed_lead_cannot_fit():
    target = SUMMARY_PREFIX + "\n\n" + _SUMMARY_END_MARKER  # empty body
    fixo_part = estimate_tokens_rough(target)
    other_tokens = _SUMMARY_TOKENS_CEILING - fixo_part + 1  # outros + fixo_part == ceiling + 1
    parts = [
        {"type": "text", "text": target},
        {"type": "text", "text": "L" * (other_tokens * 4)},
    ]
    records, log = _log_collector()

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    # Even an empty body cannot fit: the live request wins, and the measured reason is recorded.
    assert rewrote is False
    assert parts[0]["text"] == target
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING
    assert any("motivo=bloco_preservado" in line for line in records)


def test_list_markers_force_overflow_is_labelled_marcadores():
    markers = "\n".join(_skill_pruned_marker(f"s{i}") for i in range(12))
    body = "## Goal\n" + markers
    # Leave the marker part just enough room for the fixed lead but not for the 12 un-cuttable markers.
    fixo_part = estimate_tokens_rough(SUMMARY_PREFIX + "\n\n" + _SUMMARY_END_MARKER)
    target_budget = fixo_part + 100
    other_tokens = _SUMMARY_TOKENS_CEILING - target_budget
    live = {"type": "text", "text": "L" * (other_tokens * 4)}
    parts = _merged_parts(body, force_user_leading=True, prior_parts=(live,), with_image=False)
    records, log = _log_collector()

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    assert rewrote is True
    for i in range(12):
        assert parts[0]["text"].count(_skill_pruned_marker(f"s{i}")) == 1  # every marker survives
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING  # markers keep the line over
    marker_line = next(line for line in records if "layout=lista" in line)
    assert "motivo=marcadores" in marker_line
    assert "excesso=0 " not in marker_line

    # A second application is idempotent: the markers are still un-cuttable, nothing more to cut.
    again = copy.deepcopy(parts)
    cap_stored_summary_parts(again, _SUMMARY_TOKENS_CEILING)
    assert again[0]["text"] == parts[0]["text"]
    for i in range(12):
        assert again[0]["text"].count(_skill_pruned_marker(f"s{i}")) == 1
    assert _parts_text_tokens(again) > _SUMMARY_TOKENS_CEILING


# ── equality with the ceiling: the body yields, never a fabricated floor ────────────────────────


def test_fixed_part_at_ceiling_drops_body_not_bloco_preservado():
    preserved = "LIVE-REQUEST " + ("R" * (3_000 * 4))
    content = _stored("## Goal\n" + ("H" * (8_000 * 4)), preserved)
    # The lead, marker and preserved block alone land exactly on the ceiling.
    fixo = estimate_tokens_rough(SUMMARY_PREFIX + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved)
    assert estimate_tokens_rough(content) > fixo

    capped, meta = cap_stored_summary(content, fixo)

    assert meta["piso_aplicado"] is False, meta
    assert meta["motivo"] != "bloco_preservado", meta
    assert estimate_tokens_rough(capped) <= fixo, meta
    _, _, rest = capped.partition(_SUMMARY_END_MARKER)
    assert rest == "\n\n" + preserved  # the live request survives byte for byte


def test_list_fixed_part_at_ceiling_cuts_body_without_floor():
    body = "## Goal\n" + ("H" * (8_000 * 4))
    target = SUMMARY_PREFIX + "\n\n" + body + "\n\n" + _SUMMARY_END_MARKER
    fixo_part = estimate_tokens_rough(SUMMARY_PREFIX + "\n\n" + _SUMMARY_END_MARKER)
    others = _SUMMARY_TOKENS_CEILING - fixo_part  # outros + fixo_part == ceiling
    parts = [
        {"type": "text", "text": target},
        {"type": "text", "text": "L" * (others * 4)},
    ]
    records, log = _log_collector()
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    # At equality the ceiling still owns the body: it drops to the lead, not one token past.
    assert rewrote is True
    assert not any("bloco_preservado" in line for line in records)
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING
    assert _SUMMARY_END_MARKER in parts[0]["text"]


def test_header_led_string_keeps_fixed_lead_and_drops_prior_context():
    pre = "[PRIOR-CONTEXT] " + ("P" * (20_000 * 4))
    lead = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n" + SUMMARY_PREFIX
    body = "## Goal\n" + ("H" * (8_000 * 4))
    preserved = "LIVE-REQUEST " + ("R" * (1_000 * 4))
    content = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n" + pre + lead + body
        + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved
    )
    assert estimate_tokens_rough(content) > _SUMMARY_TOKENS_CEILING

    capped, meta = cap_stored_summary(content, _SUMMARY_TOKENS_CEILING)

    assert estimate_tokens_rough(capped) <= _SUMMARY_TOKENS_CEILING, meta
    assert lead in capped  # the folded delimiter + prefix survives as the lead
    assert pre not in capped  # the older prior-context text is what yields
    assert capped.endswith("\n\n" + preserved)  # the live request survives byte for byte


def test_header_led_string_without_prefix_still_caps_the_fold():
    # The merge writes the delimiter before the summary; a summary body with no recognized prefix
    # (a stubbed/aux summary) is still elidable text after it, not a reason to abandon the fold.
    pre = "[PRIOR-CONTEXT] " + ("P" * (20_000 * 4))
    lead = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n"
    body = "## Goal\n" + ("H" * (8_000 * 4))
    preserved = "LIVE-REQUEST " + ("R" * (1_000 * 4))
    content = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n" + pre + lead + body
        + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved
    )
    assert estimate_tokens_rough(content) > _SUMMARY_TOKENS_CEILING

    capped, meta = _cap(content)

    assert meta["motivo"] != "sem_lead", meta
    assert estimate_tokens_rough(capped) <= _SUMMARY_TOKENS_CEILING, meta
    assert lead in capped  # the folded delimiter survives as the fixed lead
    assert pre not in capped  # older prior-context text yields
    assert capped.endswith("\n\n" + preserved)  # the live request survives byte for byte


def test_header_led_string_without_delimiter_is_not_a_handoff():
    # No delimiter separates prior context from the summary: the line is not a recognized handoff,
    # so the ceiling must not guess a boundary -- it is returned untouched and the reason is logged.
    content = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n"
        + ("H" * (20_000 * 4)) + "\n\n" + _SUMMARY_END_MARKER
    )
    assert estimate_tokens_rough(content) > _SUMMARY_TOKENS_CEILING

    records, log = _log_collector()
    capped, meta = cap_stored_summary(content, _SUMMARY_TOKENS_CEILING, log=log)

    assert capped == content  # byte for byte: nothing to rebuild the line from
    assert meta["motivo"] == "sem_lead", meta
    assert meta["delimitadores"] == 0
    assert any("sem_lead" in line and "sem_delimitador" in line for line in records), records


def test_cited_delimiter_does_not_strand_the_real_lead():
    # The summary body quotes the merge delimiter mid-text. The last delimiter in the head is the
    # quoted one, followed by body text, while the *real* lead is the earlier delimiter followed by
    # the summary prefix. Splitting on the last delimiter strands the prefix in the prior context and
    # elides it first; the split must land on the delimiter that carries the prefix.
    pre = "[PRIOR-CONTEXT] " + ("P" * (20_000 * 4))
    lead = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n" + SUMMARY_PREFIX
    before_cite = "## Goal\n" + ("A" * (2_000 * 4))
    cited = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n"
    after_cite = "B" * (12_000 * 4)  # large enough to consume the body budget on its own
    preserved = "LIVE-REQUEST " + ("R" * (1_000 * 4))
    content = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n" + pre + lead + before_cite + cited + after_cite
        + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved
    )
    assert estimate_tokens_rough(content) > _SUMMARY_TOKENS_CEILING

    capped, meta = _cap(content)

    assert estimate_tokens_rough(capped) <= _SUMMARY_TOKENS_CEILING, meta
    assert SUMMARY_PREFIX in capped  # the real lead survives, not the cited delimiter's body
    assert "[PRIOR-CONTEXT]" not in capped  # the older prior-context text is what yields
    assert capped.endswith("\n\n" + preserved)  # the live request survives byte for byte


def test_folded_string_without_prefix_stays_idempotent():
    # A folded line whose summary body has no recognized prefix leads with the bare delimiter after
    # the first pass. The body also quotes the end marker in prose, so the real boundary is the *last*
    # marker. The second pass must read the leading delimiter as the fixed lead and split on the last
    # marker; otherwise it erases the delimiter, keeps the quoted marker, and is not idempotent.
    lead = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n"
    body = (
        "## Goal\n" + ("A" * (3_000 * 4)) + "\n\n" + _SUMMARY_END_MARKER + "\n\n"
        + ("B" * (5_000 * 4)) + "SENTINEL-MID-BODY" + ("B" * (5_000 * 4))
    )
    preserved = "LIVE-REQUEST " + ("R" * (10_500 * 4))  # over the ceiling alone
    content = lead + body + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved

    once, meta = _cap(content)
    assert meta["motivo"] == "bloco_preservado", meta
    assert once.startswith(lead), meta  # the body yields; the line is led by the delimiter
    assert once.count(_SUMMARY_END_MARKER) == 1  # the quoted marker is elided, the real one stays
    assert "SENTINEL-MID-BODY" not in once  # the post-citation body is cut, not preserved
    assert once.endswith("\n\n" + preserved)  # the live request survives byte for byte
    assert SUMMARY_PREFIX not in once

    twice, meta2 = _cap(once)
    assert meta2["motivo"] == "bloco_preservado", meta2
    assert twice.startswith(lead), meta2  # the delimiter is the fixed lead, not body
    assert twice.count(_SUMMARY_END_MARKER) == 1


def test_second_pass_keeps_lead_under_bloco_preservado():
    # bloco_preservado leaves the line above the ceiling by design. A second application must not
    # eat the folded delimiter or its summary prefix while re-cutting the over-long line.
    pre = "[PRIOR-CONTEXT] " + ("P" * (20_000 * 4))
    lead = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n" + SUMMARY_PREFIX
    body = "## Goal\n" + ("H" * (12_000 * 4))
    preserved = "LIVE-REQUEST " + ("R" * (10_500 * 4))
    content = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n" + pre + lead + body
        + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved
    )

    once, meta = _cap(content)
    assert meta["motivo"] == "bloco_preservado", meta
    assert once.startswith(lead), meta
    assert estimate_tokens_rough(once) > _SUMMARY_TOKENS_CEILING

    twice, meta2 = _cap(once)
    assert twice.startswith(lead), meta2  # delimiter + prefix survive the second pass
    assert twice.count(_MERGED_SUMMARY_DELIMITER) == 1
    assert twice.endswith("\n\n" + preserved)  # the live request survives byte for byte


def test_list_header_led_fold_is_capped():
    # A single text part carrying the whole header-led folded line is the handoff, even though it
    # starts with the merged-context header rather than the summary prefix. It must be capped to the
    # ceiling, not reported as an unrecognized target and left over the ceiling.
    pre = "[PRIOR-CONTEXT] " + ("P" * (20_000 * 4))
    lead = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n" + SUMMARY_PREFIX
    body = "## Goal\n" + ("H" * (12_000 * 4))
    preserved = "LIVE-REQUEST " + ("R" * (1_000 * 4))
    text = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n" + pre + lead + body
        + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved
    )
    parts = [{"type": "text", "text": text}]
    records, log = _log_collector()
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    assert rewrote is True
    assert not any("alvo_nao_reconhecido" in line for line in records), records
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING
    assert lead in parts[0]["text"]  # the folded delimiter + prefix survive as the lead
    assert "[PRIOR-CONTEXT]" not in parts[0]["text"]  # older prior-context text yields
    assert parts[0]["text"].endswith("\n\n" + preserved)  # the live request survives byte for byte


def test_list_folded_without_prefix_capped_like_string():
    # The delimiter-led folded part with no recognized prefix must be capped exactly as the same
    # line is when stored as a plain string: the ceiling does not depend on the container.
    lead = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n"
    body = "## Goal\n" + ("H" * (14_000 * 4))
    preserved = "LIVE-REQUEST " + ("R" * (1_000 * 4))
    text = lead + body + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved
    parts = [{"type": "text", "text": text}]
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING)

    assert rewrote is True
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING
    assert parts[0]["text"].startswith(lead)  # the delimiter survives the cut
    assert parts[0]["text"].endswith("\n\n" + preserved)  # the live request survives byte for byte
    str_capped, _ = _cap(text)
    assert parts[0]["text"] == str_capped  # same ceiling path, same result


def test_sem_lead_below_ceiling_does_not_log():
    # A header-led line with no delimiter is not a handoff. Below the ceiling there is nothing to
    # cap, so it stays untouched and no ceiling log is emitted (the log is only for a real cut).
    content = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n" + "short prior context"
        + "\n\n" + _SUMMARY_END_MARKER
    )
    assert estimate_tokens_rough(content) <= _SUMMARY_TOKENS_CEILING
    records, log = _log_collector()

    capped, meta = cap_stored_summary(content, _SUMMARY_TOKENS_CEILING, log=log)

    assert capped == content
    assert meta["motivo"] == "sem_lead", meta
    assert not any("sem_lead" in line for line in records), records


def test_no_markers_reports_not_preserved():
    content = _stored("## Goal\nshort body " + ("W" * 200))

    _, meta = _cap(content)

    assert meta["marcadores_preservados"] is False  # ``all([])`` must not read as preserved


# ── end-to-end through ``_finalize_compressed`` ─────────────────────────────────────────────────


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


def test_below_ceiling_carrier_untouched(caplog):
    handoff = SUMMARY_PREFIX + "\n## Goal\nshort body"
    carrier = {
        "role": "user",
        "content": [
            {"type": "text", "text": handoff + "\n\n" + _SUMMARY_END_MARKER},
            {"type": "text", "text": "LIVE short"},
        ],
        COMPRESSED_SUMMARY_METADATA_KEY: True,
    }
    before = copy.deepcopy(carrier)
    compressor = _mk_compressor()
    caplog.set_level(logging.INFO, logger="agent.context_compressor")

    out = compressor._finalize_compressed([carrier], [], 1, False)

    row = next(m for m in out if m.get(COMPRESSED_SUMMARY_METADATA_KEY))
    assert row["content"] == before["content"]  # byte for byte
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("summary ceiling:")]
    assert not lines  # no ceiling log when nothing was cut


# ── cited end marker: the lead search must not give up (H1/H3) ───────────────────────────────────


def _cited_marker_line() -> tuple[str, str]:
    """Header-led folded line whose body quotes the end marker after the real lead."""
    pre = "[PRIOR-CONTEXT] " + ("P" * (2_000 * 4))
    lead = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n" + SUMMARY_PREFIX
    before_cite = "## Goal\n" + ("A" * (3_000 * 4))
    cited = "\n\n" + _SUMMARY_END_MARKER + "\n\n"
    after_cite = "B" * (12_000 * 4)
    preserved = "LIVE-REQUEST " + ("R" * (1_000 * 4))
    content = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n" + pre + lead + before_cite + cited + after_cite
        + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved
    )
    return content, preserved


def test_cited_end_marker_in_body_still_caps_string():
    content, preserved = _cited_marker_line()
    assert estimate_tokens_rough(content) > _SUMMARY_TOKENS_CEILING
    records, log = _log_collector()

    capped, meta = cap_stored_summary(content, _SUMMARY_TOKENS_CEILING, log=log)

    assert estimate_tokens_rough(capped) <= _SUMMARY_TOKENS_CEILING, meta
    assert meta["motivo"] != "sem_lead", meta
    assert SUMMARY_PREFIX in capped  # the real lead survives
    assert "[PRIOR-CONTEXT]" not in capped  # older prior-context text yields first
    assert capped.endswith("\n\n" + preserved)  # the live request survives byte for byte
    assert not any("sem_lead" in line for line in records), records


def test_cited_end_marker_in_body_still_caps_list():
    content, preserved = _cited_marker_line()
    parts = [{"type": "text", "text": content}]
    records, log = _log_collector()
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    assert rewrote is True
    assert not any("alvo_nao_reconhecido" in line for line in records), records
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING
    assert SUMMARY_PREFIX in parts[0]["text"]
    assert "[PRIOR-CONTEXT]" not in parts[0]["text"]
    assert parts[0]["text"].endswith("\n\n" + preserved)


def test_prefix_led_cited_end_marker_uses_last_boundary():
    body = "## Goal\n" + ("A" * (2_000 * 4))
    cited = "\n\n" + _SUMMARY_END_MARKER + "\n\n"
    after_cite = "B" * (14_000 * 4)
    preserved = "LIVE-REQUEST " + ("R" * (1_000 * 4))
    content = (
        SUMMARY_PREFIX + "\n" + body + cited + after_cite
        + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved
    )
    assert estimate_tokens_rough(content) > _SUMMARY_TOKENS_CEILING

    capped, meta = _cap(content)

    assert estimate_tokens_rough(capped) <= _SUMMARY_TOKENS_CEILING, meta
    assert meta["motivo"] != "bloco_preservado", meta  # the cited marker is not the boundary
    assert capped.rsplit(_SUMMARY_END_MARKER, 1)[-1] == "\n\n" + preserved  # real boundary last
    assert capped.endswith("\n\n" + preserved)


def test_cited_delimiter_after_cited_marker_keeps_real_lead():
    # The body quotes the end marker, and right after it quotes the merge delimiter. That cited
    # delimiter lands in the window after the penultimate marker with no summary prefix following it,
    # while the real lead (delimiter + prefix) is earlier. The search must prefer a prefix-followed
    # delimiter over the whole head before falling back to the window's last delimiter; otherwise
    # the cited one becomes the split and strands the real lead in the elided prior context.
    pre = "[PRIOR-CONTEXT] " + ("P" * (20_000 * 4))
    lead = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n" + SUMMARY_PREFIX
    before_cite = "## Goal\n" + ("A" * (3_000 * 4))
    cited_marker = "\n\n" + _SUMMARY_END_MARKER + "\n\n"
    cited_delim = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n"
    after_cite = "B" * (12_000 * 4)
    preserved = "LIVE-REQUEST " + ("R" * (1_000 * 4))
    content = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n" + pre + lead + before_cite + cited_marker
        + cited_delim + after_cite + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved
    )
    assert estimate_tokens_rough(content) > _SUMMARY_TOKENS_CEILING

    capped, meta = _cap(content)

    assert estimate_tokens_rough(capped) <= _SUMMARY_TOKENS_CEILING, meta
    assert capped.startswith(lead)  # the real lead is at the start, not stranded in ``pre``
    assert SUMMARY_PREFIX in capped
    assert "[PRIOR-CONTEXT]" not in capped  # prior context may yield
    assert capped.endswith("\n\n" + preserved)  # the live request survives byte for byte


# ── list target: newest handoff, even when a header-led old one is parts[0] (H2) ────────────────


def test_list_targets_newest_handoff_when_first_part_is_header_led_old():
    old_body = "## Goal\n" + ("O" * (500 * 4))
    old_text = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n[PRIOR-CONTEXT] old prior\n"
        + "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n" + SUMMARY_PREFIX
        + "\n" + old_body + "\n\n" + _SUMMARY_END_MARKER
    )
    new_text = SUMMARY_PREFIX + "\n## Goal\n" + ("N" * (14_000 * 4)) + "\n\n" + _SUMMARY_END_MARKER
    parts = [{"type": "text", "text": old_text}, {"type": "text", "text": new_text}]
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING)

    assert rewrote is True
    assert parts[0]["text"] == old_text  # the older header-led handoff is byte for byte
    assert parts[-1]["text"] != new_text  # the newest handoff was the one cut
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING


# ── older handoffs are elided before a false ``bloco_preservado`` (I1) ─────────────────────────


def _header_led_old(old_tokens: int) -> str:
    return (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n[PRIOR-CONTEXT] old prior\n"
        + "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n" + SUMMARY_PREFIX
        + "\n## Goal\n" + ("O" * (old_tokens * 4)) + "\n\n" + _SUMMARY_END_MARKER
    )


def _new_handoff(new_tokens: int = 3_000) -> str:
    return SUMMARY_PREFIX + "\n## Goal\n" + ("N" * (new_tokens * 4)) + "\n\n" + _SUMMARY_END_MARKER


@pytest.mark.parametrize("old_tokens", [12_000, 10_000, 8_900])
def test_list_elides_old_handoff_before_false_bloco_preservado(old_tokens):
    old_text, new_text = _header_led_old(old_tokens), _new_handoff()
    parts = [{"type": "text", "text": old_text}, {"type": "text", "text": new_text}]
    records, log = _log_collector()
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    assert rewrote is True
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING
    assert parts[1]["text"] == new_text  # the newest handoff is byte for byte
    assert SUMMARY_PREFIX in parts[0]["text"]  # the old handoff's fixed lead survives
    assert _SUMMARY_END_MARKER in parts[0]["text"]
    assert "[PRIOR-CONTEXT]" not in parts[0]["text"]  # its elidable prior context yields
    line = next(line for line in records if "layout=lista" in line)
    assert "motivo=bloco_preservado" not in line  # no live request was over the ceiling
    assert "excesso=0 " in line


def test_list_partial_old_handoff_cut_keeps_new_summary():
    # ~10k, not 12k: the line fits by cutting only part of the old handoff, so the newest summary
    # must not be squeezed to its floor.
    old_text, new_text = _header_led_old(10_000), _new_handoff()
    parts = [{"type": "text", "text": old_text}, {"type": "text", "text": new_text}]

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING)

    assert rewrote is True
    assert parts[1]["text"] == new_text
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING
    _, _, old_body_after, _, _ = _stored_handoff_parts(parts[0]["text"])
    assert len(old_body_after) >= 400  # a partial cut, not the old handoff driven to its floor


def test_list_elides_oldest_handoff_not_the_newest():
    # ``[S3 (newest, parts[0]), S2 (middle), S1 (oldest, largest)]``: one partial cut must go to the
    # oldest handoff, leaving the middle one whole. The target in parts[0] is the newest.
    s3_text = _new_handoff(3_000)
    s2_text = _new_handoff(4_000)
    s1_text = _header_led_old(6_000)
    parts = [
        {"type": "text", "text": s3_text},
        {"type": "text", "text": s2_text},
        {"type": "text", "text": s1_text},
    ]
    s1_body_before = _stored_handoff_parts(s1_text)[2]
    assert _parts_text_tokens(parts) > _SUMMARY_TOKENS_CEILING

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING)

    assert rewrote is True
    assert parts[0]["text"] == s3_text  # the newest handoff (the target) is never elided
    assert _stored_handoff_parts(parts[1]["text"])[2] == _stored_handoff_parts(s2_text)[2]
    assert _stored_handoff_parts(parts[2]["text"])[2] != s1_body_before  # the oldest yields first
    assert _parts_text_tokens(parts) <= _SUMMARY_TOKENS_CEILING


def test_list_log_counts_elided_handoffs():
    old_text, new_text = _header_led_old(12_000), _new_handoff()
    parts = [{"type": "text", "text": old_text}, {"type": "text", "text": new_text}]
    records, log = _log_collector()

    cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    line = next(line for line in records if "layout=lista" in line)
    assert "elididos=1" in line


def test_list_log_counts_zero_elided_handoffs():
    body = "## Goal\n" + ("Z" * (14_000 * 4))
    parts = _merged_parts(body, force_user_leading=True)
    records, log = _log_collector()

    rewrote = cap_stored_summary_parts(parts, _SUMMARY_TOKENS_CEILING, log=log)

    assert rewrote is True
    line = next(line for line in records if "layout=lista" in line)
    assert "elididos=0" in line


# ── idempotency under bloco_preservado with a skill marker in prior context (H4.4/H4.5) ────────


def test_bloco_preservado_keeps_skill_marker_and_lead_across_passes():
    marker = _skill_pruned_marker("nome-longo-de-skill")
    pre = "[PRIOR-CONTEXT] " + ("P" * (20_000 * 4)) + "\n" + marker + "\n"
    lead = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n" + SUMMARY_PREFIX
    body = "## Goal\n" + ("H" * (12_000 * 4))
    preserved = "LIVE-REQUEST " + ("R" * (10_500 * 4))  # over the ceiling alone
    content = (
        _MERGED_PRIOR_CONTEXT_HEADER + "\n" + pre + lead + body
        + "\n\n" + _SUMMARY_END_MARKER + "\n\n" + preserved
    )

    once, meta = _cap(content)
    assert meta["motivo"] == "bloco_preservado", meta
    assert marker in once  # the marker line is preserved in the prior-context remainder
    assert lead in once  # the folded delimiter + prefix is the lead
    assert once.endswith("\n\n" + preserved)

    twice, meta2 = _cap(once)
    assert marker in twice, meta2  # the second pass cannot drop the marker
    assert lead in twice, meta2  # nor eat the delimiter/prefix
    assert estimate_tokens_rough(twice) <= estimate_tokens_rough(once)  # nor grow the line
    assert twice.endswith("\n\n" + preserved)

    thrice, meta3 = _cap(twice)
    assert marker in thrice, meta3
    assert lead in thrice, meta3
    assert estimate_tokens_rough(thrice) <= estimate_tokens_rough(twice)
    assert thrice.endswith("\n\n" + preserved)


def test_second_pass_on_capped_line_is_noop():
    content = _stored("## Goal\n" + ("K" * (20_000 * 4)))
    assert estimate_tokens_rough(content) > _SUMMARY_TOKENS_CEILING

    once, meta = _cap(content)
    assert meta["antes_tok"] > _SUMMARY_TOKENS_CEILING, meta
    assert estimate_tokens_rough(once) <= _SUMMARY_TOKENS_CEILING, meta
    assert once != content  # the first pass actually cut the line
    twice, _ = _cap(once)

    assert twice == once  # a capped line reprocesses byte for byte
