"""Ceiling on the stored summary line and the summarizer-input stub.

Three owners, one funnel: the stored handoff line (`cap_stored_summary`, and its list carrier
`cap_stored_summary_parts` / `cap_stored_summaries`) must fit the summary-token ceiling including the
preserved live request and the protected tail; the finished summary handed back to callers is capped
by `cap_summary_to_ceiling`; and a bulky, reproducible tool result reaches the summarizer as the
one-line `summary_input_tool_stub` while the transcript keeps the full body.

Origin-module symbols of the merged tail helpers are read lazily through their compaction modules and
``session_rules.turns`` so this module never imports ``agent.context_compressor`` (cycle).
"""

from __future__ import annotations

import re
from typing import Any


def summary_input_tool_stub(tool_name: str, tool_args: str, content: str) -> str | None:
    """One-line stub for a bulky tool result on its way into the summarizer, else None.

    Only ``skill_view`` bodies, ``search_files`` results and ``read_file`` *directory listings* qualify:
    each is reproducible with one call, so its full body is prompt weight without being summary
    substance. A ``read_file`` of a real file stays whole (its content may be what the summary must
    carry), as do failures, already-demoted stubs, and anything under the demotion floor. The skill
    stub keeps the canonical reload marker so :func:`_collect_ghosted_skill_names` still finds the name.
    """
    from agent.compaction.attempt import _LEAN_TAIL_DEMOTE_MIN_CHARS, is_demoted_stub
    from agent.compaction.stubs import (
        _is_summary_stub, _json_dict, _result_failure_suffix, _skill_pruned_marker, _str_arg,
    )

    if not isinstance(content, str) or len(content) <= _LEAN_TAIL_DEMOTE_MIN_CHARS:
        return None
    if _result_failure_suffix(content) or _is_summary_stub(content) or is_demoted_stub(content):
        return None
    args = _json_dict(tool_args)
    if tool_name == "skill_view":
        skill = _str_arg(args, "name")
        return f"[skill_view] name={skill} ({len(content):,} chars) {_skill_pruned_marker(skill)}" if skill else None
    if tool_name == "search_files":
        count = m.group(1) if (m := re.search(r'"total_count"\s*:\s*(\d+)', content)) else "?"
        return (
            f"[search_files] {_str_arg(args, 'target', 'content')} search for "
            f"'{_str_arg(args, 'pattern', '?')}' in {_str_arg(args, 'path', '.')} -> {count} matches; "
            "re-run `search_files` to recover."
        )
    if tool_name == "read_file":
        payload = _json_dict(content)
        if payload.get("is_directory") is not True:
            return None
        total = payload.get("total_entries")
        count = f"{total:,}" if isinstance(total, int) and not isinstance(total, bool) else "?"
        where = _str_arg(args, "path") or str(payload.get("path") or "?")
        return f"[read_file] {where} is a directory ({count} entries); re-run `read_file` on the directory to recover."
    return None


def _protected_summary_headings() -> tuple[str, ...]:
    """Headings of the deterministic handoff blocks appended after the model text."""
    from agent.compaction.anchors import _LEAN_ANCHOR_HEADING
    from agent.compaction.attempt import SKILL_SAFETY_HEADING
    from agent.compaction.skills import (
        _LEAN_RECOVERY_HEADING, _LEAN_USER_MESSAGES_HEADING, _PRUNED_SKILLS_SECTION_HEADING,
    )
    return (
        _PRUNED_SKILLS_SECTION_HEADING, _LEAN_ANCHOR_HEADING, _LEAN_USER_MESSAGES_HEADING,
        _LEAN_RECOVERY_HEADING, SKILL_SAFETY_HEADING,
    )


def _split_protected_sections(summary: str) -> tuple[str, list[str]]:
    """``(mutable body, protected blocks)``: each block starts at a known heading line and runs to the
    next protected heading, so a size cap never cuts through one."""
    starts = sorted({
        m.start()
        for heading in _protected_summary_headings()
        for m in re.finditer(r"(?m)^" + re.escape(heading), summary)
    })
    if not starts:
        return summary, []
    ends = [*starts[1:], len(summary)]
    return summary[:starts[0]].rstrip(), [summary[start:end].strip("\n") for start, end in zip(starts, ends)]


def _cap_summary_text(summary: str, token_limit: int) -> str:
    """``summary`` as head + elision marker + tail within ``token_limit``, keeping protected blocks whole.

    Budgets are checked with :func:`estimate_tokens_rough` (UTF-8 bytes, CJK per char), not
    ``len()``: the invariant the callers assert is that estimator, and non-ASCII text can carry more
    tokens than its char count suggests. The char budget is found by binary search because the
    estimator is monotonic in the retained head/tail length.
    """
    from agent.compaction.stubs import ELISION_MARKER_MAX_LEN, elide_middle
    from agent.model_metadata import CHARS_PER_TOKEN, estimate_tokens_rough

    body, blocks = _split_protected_sections(summary)
    tail_text = "".join("\n\n" + block for block in blocks)
    token_budget = token_limit - estimate_tokens_rough(tail_text) - 1  # one token of ceil() slack
    if not body:
        return tail_text
    if token_budget <= 0:
        return elide_middle(body, 0, 0) + tail_text

    def render(char_budget: int) -> str:
        if char_budget <= ELISION_MARKER_MAX_LEN:
            return elide_middle(body, 0, 0) + tail_text
        head = (char_budget - ELISION_MARKER_MAX_LEN) * 2 // 3
        tail = char_budget - ELISION_MARKER_MAX_LEN - head
        return elide_middle(body, head, tail) + tail_text

    low, high, best = 0, token_budget * CHARS_PER_TOKEN, render(0)
    while low <= high:
        mid = (low + high) // 2
        candidate = render(mid)
        if estimate_tokens_rough(candidate) <= token_limit:
            best, low = candidate, mid + 1
        else:
            high = mid - 1
    return best


# The deterministic tail (Pruned Skills, anchor index, verbatim user messages, recovery footer,
# Skill Safety Rule) may claim at most this share of the handoff; the model text keeps the rest.
_PROTECTED_TAIL_SHARE_MAX = 0.5
# Preferred amount of model text in a handoff: the body is held here only while the whole line still
# fits. The ceiling wins; when the preserved block alone (plus prefix and marker) is over it, the
# block is the live request and is never cut — that is the one case allowed to exceed the ceiling.
_MIN_HANDOFF_BODY_TOKENS = 1_200


def _split_marker_lines(text: str, marker_prefix: str) -> tuple[str, str]:
    """``(elidable text, marker lines)``: a ``[SKILL_PRUNED:`` line is never cut.

    Only a line that *is* the marker survives: after ``strip()`` it must start with ``marker_prefix``
    and the whole line must match the canonical prune-marker shape — the ``reload with
    skill_view(name='…')`` clause, whatever prose sits between, and a closing ``]`` with nothing after
    it. Matching the whole line (not a substring) keeps prose that merely quotes the prefix mid-line
    elidable, while a marker with a long skill name (past ``ELISION_MARKER_MAX_LEN``) still survives;
    the short ``<= ELISION_MARKER_MAX_LEN`` escape is kept for a prefix plus a short rest.
    """
    if marker_prefix not in text:
        return text, ""
    from agent.compaction.stubs import ELISION_MARKER_MAX_LEN

    marker_line_re = re.compile(
        re.escape(marker_prefix) + r"[^\]\n]*reload with skill_view\(name='[^']+'\)\]"
    )
    kept: list[str] = []
    rest: list[str] = []
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        is_marker = stripped.startswith(marker_prefix) and (
            marker_line_re.fullmatch(stripped) is not None
            or len(stripped) <= ELISION_MARKER_MAX_LEN
        )
        (kept if is_marker else rest).append(line)
    return "".join(rest), "".join(kept)


def _shrink_text(text: str, char_budget: int, marker_prefix: str) -> str:
    """``text`` within ``char_budget`` chars by eliding its middle, keeping every marker line whole."""
    from agent.compaction.stubs import ELISION_MARKER_MAX_LEN, elide_middle

    if len(text) <= char_budget:
        return text
    rest, markers = _split_marker_lines(text, marker_prefix)
    if not rest:
        return markers
    available = char_budget - len(markers)
    if available <= ELISION_MARKER_MAX_LEN:
        return markers
    head = (available - ELISION_MARKER_MAX_LEN) * 2 // 3
    tail = available - ELISION_MARKER_MAX_LEN - head
    return elide_middle(rest, head, tail) + markers


def _cap_text_preserving_markers(text: str, token_limit: int, marker_prefix: str) -> str:
    """Cap the mutable part to ``token_limit`` estimated tokens, keeping prune-marker lines intact."""
    from agent.compaction.stubs import ELISION_MARKER_MAX_LEN, elide_middle
    from agent.model_metadata import CHARS_PER_TOKEN, estimate_tokens_rough

    if estimate_tokens_rough(text) <= token_limit:
        return text
    rest, markers = _split_marker_lines(text, marker_prefix)

    def render(char_budget: int) -> str:
        if not rest:
            return markers
        available = char_budget - len(markers)
        if available <= ELISION_MARKER_MAX_LEN:
            return markers
        head = (available - ELISION_MARKER_MAX_LEN) * 2 // 3
        tail = available - ELISION_MARKER_MAX_LEN - head
        return elide_middle(rest, head, tail) + markers

    high = max(len(text), token_limit * CHARS_PER_TOKEN)
    low, best = 0, render(0)
    while low <= high:
        mid = (low + high) // 2
        candidate = render(mid)
        if estimate_tokens_rough(candidate) <= token_limit:
            best, low = candidate, mid + 1
        else:
            high = mid - 1
    return best


def _cap_summary_text_with_tail_meta(summary: str, token_limit: int) -> tuple[str, bool]:
    """``(capped summary, tail_was_cut)``: body and protected tail share ``token_limit``.

    Each protected block keeps its heading line verbatim; only its interior is cuttable, and a
    ``[SKILL_PRUNED:`` line that is the whole line is never cut. Interiors are shrunk largest-first
    until the tail fits ``_PROTECTED_TAIL_SHARE_MAX`` of the ceiling. The body then gets the remaining
    budget; the ``_MIN_HANDOFF_BODY_TOKENS`` floor is clamped to what the tail leaves so it can never,
    by itself, push the result over ``token_limit`` (an over-budget preserved block is measured, never
    cut).
    """
    from agent.compaction.stubs import SKILL_PRUNED_MARKER_PREFIX
    from agent.model_metadata import CHARS_PER_TOKEN, estimate_tokens_rough

    body, blocks = _split_protected_sections(summary)
    split_blocks: list[list[str]] = []
    for block in blocks:
        header, _, interior = block.partition("\n")
        split_blocks.append([header, interior])

    def tail_text() -> str:
        return "".join(
            "\n\n" + header + (("\n" + interior) if interior else "")
            for header, interior in split_blocks
        )

    tail_budget = max(0, int(token_limit * _PROTECTED_TAIL_SHARE_MAX))
    original_tail_tokens = estimate_tokens_rough(tail_text())
    tail_cut = original_tail_tokens > tail_budget
    while estimate_tokens_rough(tail_text()) > tail_budget:
        excess = estimate_tokens_rough(tail_text()) - tail_budget
        shrunk = False
        for idx in sorted(range(len(split_blocks)), key=lambda i: len(split_blocks[i][1]), reverse=True):
            interior = split_blocks[idx][1]
            if not interior:
                continue
            reduction = max(1, excess * CHARS_PER_TOKEN, len(interior) // 10)
            target = max(0, len(interior) - reduction)
            new_interior = _shrink_text(interior, target, SKILL_PRUNED_MARKER_PREFIX)
            if len(new_interior) < len(interior):
                split_blocks[idx][1] = new_interior
                shrunk = True
                break
        if not shrunk:
            break

    tail_tokens = estimate_tokens_rough(tail_text())
    available = token_limit - tail_tokens - 1  # one token of ceil()/join slack
    # The floor is a preference, never a right: on a budget that leaves no room the body drops to
    # zero tokens (marker lines aside) instead of forcing one token past the ceiling.
    piso = min(_MIN_HANDOFF_BODY_TOKENS, max(0, available))
    body_budget = max(available, piso)
    body_text = _cap_text_preserving_markers(body, body_budget, SKILL_PRUNED_MARKER_PREFIX) if body else ""
    return body_text + tail_text(), tail_cut


def cap_stored_summaries(
    messages: list[dict[str, Any]], token_limit: int, log: Any = None,
) -> None:
    """Apply :func:`cap_stored_summary` to every summary carrier in ``messages`` in place.

    A carrier's ``content`` is either the stored string (the standalone summary row) or a multimodal
    part list (``_merge_summary_into_tail_row`` folds the summary into a live tail row that may carry
    images). Both layouts are capped; the part list only rewrites the text part holding the end marker
    and leaves every other part byte for byte.
    """
    from session_rules.turns import COMPRESSED_SUMMARY_METADATA_KEY
    from session_rules.turns import _SUMMARY_END_MARKER

    for msg in messages:
        if not isinstance(msg, dict) or not msg.get(COMPRESSED_SUMMARY_METADATA_KEY):
            continue
        content = msg.get("content")
        if isinstance(content, list):
            cap_stored_summary_parts(content, token_limit, log=log)
            continue
        if not isinstance(content, str) or _SUMMARY_END_MARKER not in content:
            continue
        capped, meta = cap_stored_summary(content, token_limit, log=log)
        if capped == content:
            continue
        msg["content"] = capped
        if log is not None:
            log(
                "summary ceiling: motivo=%s antes=%d depois=%d handoff=%d resto=%d marcadores=%s excesso=%d layout=string",
                meta["motivo"], meta["antes_tok"], meta["depois_tok"],
                meta["handoff_tok"], meta["resto_tok"], meta["marcadores_preservados"],
                max(0, meta["depois_tok"] - token_limit),
            )


def _fixed_lead(text: str) -> str:
    """The immutable lead of a stored handoff text part: the prefix, or the merged delimiter [+ prefix].

    ``_merge_summary_into_tail_row`` puts the summary prefix first (``force_user_leading``) or after the
    merged-context delimiter (the folded tail row). On the folded layout the delimiter is the minimum
    fixed lead: the prefix that follows it is optional, so a summary body without one is still elidable
    text after the delimiter rather than a reason to abandon the fold. A part that carries the end
    marker but starts neither way quotes it in prose and is not a handoff lead, so it is not a cut target.
    """
    from session_rules.turns import (
        LEGACY_SUMMARY_PREFIX, SUMMARY_PREFIX, _HISTORICAL_SUMMARY_PREFIXES,
    )
    from session_rules.turns import _MERGED_SUMMARY_DELIMITER

    prefixes = (SUMMARY_PREFIX, LEGACY_SUMMARY_PREFIX, *_HISTORICAL_SUMMARY_PREFIXES)
    for candidate in prefixes:
        if candidate and text.startswith(candidate):
            return candidate
    delim = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n"
    if text.startswith(delim):
        tail = text[len(delim):]
        for candidate in prefixes:
            if candidate and tail.startswith(candidate):
                return delim + candidate
        return delim
    return ""


def _last_folded_delimiter_index(head: str, delim: str, prefixes: tuple[str, ...]) -> int:
    """Index in ``head`` (the text before the last end marker) of the folded lead delimiter, or -1.

    The merge writes the summary last, so a delimiter *after* the penultimate end marker is preferred as
    the lead: an earlier one usually leads an older handoff nested in the prior-context text. Among the
    window, prefer the last one followed by a known summary prefix -- the true lead -- so a delimiter the
    summary body merely cites does not become the cut boundary and strand the real lead in ``pre``. When
    the window after the penultimate marker holds no delimiter, repeat the search over the whole ``head``
    (same prefix preference): a delimiter before the penultimate marker must not blank the search. Only a
    handoff with no delimiter at all returns -1. With no prefix-followed delimiter, fall back to the last
    one (the prefix is optional on a fold).
    """
    from session_rules.turns import _SUMMARY_END_MARKER

    earlier_end = head.rfind(_SUMMARY_END_MARKER)
    start = earlier_end + len(_SUMMARY_END_MARKER) if earlier_end >= 0 else 0
    window = [m.start() for m in re.finditer(re.escape(delim), head) if m.start() >= start]
    whole = [m.start() for m in re.finditer(re.escape(delim), head)]

    def preferred(positions: list[int]) -> list[int]:
        return [pos for pos in positions if any(p and head.startswith(p, pos + len(delim)) for p in prefixes)]

    # First the window, then the whole head, each preferring a delimiter a known summary prefix
    # follows. A delimiter the body merely cites can sit in the window with no prefix after it while
    # the real lead (prefix-followed) is earlier; searching the whole head for a prefix before
    # falling back to the window's last delimiter keeps that cited one from stranding the real lead.
    for positions in (window, whole):
        with_prefix = preferred(positions)
        if with_prefix:
            return with_prefix[-1]
    for positions in (window, whole):
        if positions:
            return positions[-1]
    return -1


def _parts_text_tokens(parts: list[Any]) -> int:
    """Rough tokens of the concatenated text parts of a multimodal content list."""
    from agent.model_metadata import estimate_tokens_rough

    return estimate_tokens_rough(
        "".join(p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str))
    )


def _parts_text_tokens_excluding(parts: list[Any], target: Any) -> int:
    """Rough tokens of every text part except ``target`` (one joined estimate)."""
    from agent.model_metadata import estimate_tokens_rough

    return estimate_tokens_rough(
        "".join(
            p["text"]
            for p in parts
            if isinstance(p, dict) and isinstance(p.get("text"), str) and p is not target
        )
    )


def _stored_handoff_parts(content: str) -> tuple[str, str, str, str, str] | None:
    """``(pre, lead, body, sep, rest)`` of a recognized stored handoff, or ``None``.

    ``lead`` is the fixed lead: a summary prefix at the start (the ``force_user_leading`` merge) or,
    on a folded tail row, the last ``_MERGED_SUMMARY_DELIMITER`` before the end marker together with
    the prefix that follows it (the prefix is optional: a summary body without one is still elidable
    text after the delimiter, not a reason to abandon the fold). ``pre`` is elidable prior-context
    text before the lead (only in that header-led layout), ``body`` the elidable model text after the
    lead, ``sep`` the end marker and ``rest`` the preserved live request after it. In the folded
    layout the marker is written last by the merge, so the boundary is the *last* end marker (an
    earlier one only quotes the prior row in prose) and the lead is the last delimiter before it that
    has a known prefix after it, falling back to the last delimiter when none does -- this keeps a
    delimiter the summary body merely cites from being mistaken for the lead.
    """
    from session_rules.turns import (
        LEGACY_SUMMARY_PREFIX, SUMMARY_PREFIX, _HISTORICAL_SUMMARY_PREFIXES,
    )
    from session_rules.turns import (
        _MERGED_PRIOR_CONTEXT_HEADER, _MERGED_SUMMARY_DELIMITER, _SUMMARY_END_MARKER,
    )

    prefixes = (SUMMARY_PREFIX, LEGACY_SUMMARY_PREFIX, *_HISTORICAL_SUMMARY_PREFIXES)
    delim = "\n\n" + _MERGED_SUMMARY_DELIMITER + "\n\n"
    lead = _fixed_lead(content)
    if lead:
        if lead.startswith(delim):
            # Folded tail part: the marker is written last by the merge, so the last one is the
            # boundary and any earlier one only quotes the prior row in prose.
            boundary = content.rfind(_SUMMARY_END_MARKER)
            if boundary < 0:
                return None
            head = content[:boundary]
            return "", lead, head[len(lead):], _SUMMARY_END_MARKER, content[boundary + len(_SUMMARY_END_MARKER):]
        boundary = content.rfind(_SUMMARY_END_MARKER)
        if boundary < 0:
            return None
        return "", lead, content[len(lead):boundary], _SUMMARY_END_MARKER, content[boundary + len(_SUMMARY_END_MARKER):]
    if not content.startswith(_MERGED_PRIOR_CONTEXT_HEADER + "\n"):
        return None
    boundary = content.rfind(_SUMMARY_END_MARKER)
    if boundary < 0:
        return None
    head = content[:boundary]
    rest = content[boundary + len(_SUMMARY_END_MARKER):]
    idx = _last_folded_delimiter_index(head, delim, prefixes)
    if idx < 0:
        return None
    after = head[idx + len(delim):]
    prefix = next((p for p in prefixes if p and after.startswith(p)), None)
    lead = delim if prefix is None else delim + prefix
    return head[:idx], lead, head[idx + len(lead):], _SUMMARY_END_MARKER, rest


def _handoff_target(parts: list[Any], alvos: list[dict], summary_prefixes: tuple[str, ...]) -> dict:
    """Which recognized handoff is the newest: the first part when the merge put the summary first,
    otherwise the last (the newest handoff ends the line)."""
    if len(alvos) == 1:
        return alvos[0]
    if alvos[0] is parts[0] and alvos[0]["text"].startswith(summary_prefixes):
        return alvos[0]
    return alvos[-1]


def _elide_older_handoffs(parts: list[Any], alvos: list[dict], target: dict, token_limit: int) -> int:
    """Cap every *other* recognized handoff (oldest first) to what the remaining parts leave,
    never below its own fixed lead; return how many changed."""
    from agent.model_metadata import estimate_tokens_rough

    ordem = list(reversed(alvos)) if len(alvos) > 1 and target is alvos[0] else alvos
    elididos = 0
    for part in ordem:
        if part is target:
            continue
        if _parts_text_tokens(parts) <= token_limit:
            break
        other = _stored_handoff_parts(part["text"])
        if other is None:
            continue
        _, other_lead, _, other_sep, other_rest = other
        fixo_other = estimate_tokens_rough(other_lead + "\n\n" + other_sep + other_rest)
        outros_other = _parts_text_tokens_excluding(parts, part)
        orcamento_other = max(fixo_other, token_limit - outros_other)
        capped_other, _ = cap_stored_summary(part["text"], orcamento_other)
        if capped_other != part["text"]:
            part["text"] = capped_other
            elididos += 1
    return elididos


def _recut_until_fits(
    parts: list[Any], target: dict, text: str, fixo_part: int, budget: int,
    token_limit: int, motivo: str, meta: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Re-cut the marker part while join/ceil rounding leaves the whole line over the ceiling,
    never below the part's own fixed lead; returns the measured reason and metadata."""
    for _ in range(3):
        excess = _parts_text_tokens(parts) - token_limit
        new_budget = max(fixo_part, budget - excess)
        if excess <= 0 or new_budget >= budget:
            break
        previous = target["text"]
        recapped, meta = cap_stored_summary(text, new_budget)
        target["text"] = recapped
        budget = new_budget
        motivo = meta["motivo"]
        if recapped == previous:
            break
    return motivo, meta


def _log_ceiling(log: Any, motivo: str, antes: int, depois: int, meta: dict[str, Any],
                 token_limit: int, note: str, elididos: int) -> None:
    log(
        "summary ceiling: motivo=%s antes=%d depois=%d handoff=%d resto=%d marcadores=%s excesso=%d layout=lista%s elididos=%d",
        motivo, antes, depois, meta["handoff_tok"], meta["resto_tok"],
        meta["marcadores_preservados"], max(0, depois - token_limit), note, elididos,
    )


def cap_stored_summary_parts(
    parts: list[Any], token_limit: int, *, log: Any = None,
) -> bool:
    """Cap the text part carrying ``_SUMMARY_END_MARKER`` so the whole line fits ``token_limit``.

    The marker part is only one text part of the row; the live request (and any images) ride the
    others. So the ceiling is charged against the whole line: ``outros`` is the text-token cost of
    every other part, and the marker part gets ``token_limit - outros``. Before declaring the other
    parts the preserved live request, every *other* recognized handoff is elided from the oldest to
    the newest -- the target (newest) is never elided -- each capped to what the remaining parts
    leave; only when the line still exceeds after all of them sit at their floor are the rest the
    live request, the marker part drops to its minimum, and the measured reason is
    ``bloco_preservado`` (the only over-ceiling case).
    Images and every non-target part that is not an older handoff are left byte for byte.

    The target is a text part whose lead is a summary prefix (the first part when the merge put the
    summary first, otherwise the last -- the newest handoff ends the line); a part that only quotes the
    end marker in prose is not a target. The fixed lead, end marker and preserved block come from the
    same :func:`_stored_handoff_parts` tuple :func:`cap_stored_summary` cuts, so the list and string
    layouts agree on which end marker is the boundary (the last one). Returns True when the marker
    part was rewritten.
    """
    from agent.compaction.stubs import SKILL_PRUNED_MARKER_PREFIX
    from agent.model_metadata import estimate_tokens_rough
    from session_rules.turns import (
        LEGACY_SUMMARY_PREFIX, SUMMARY_PREFIX, _HISTORICAL_SUMMARY_PREFIXES,
    )
    from session_rules.turns import _SUMMARY_END_MARKER

    candidates = [
        part for part in parts
        if isinstance(part, dict) and part.get("type") == "text"
        and isinstance(part.get("text"), str) and _SUMMARY_END_MARKER in part["text"]
    ]
    if not candidates:
        if log is not None:
            tokens = _parts_text_tokens(parts)
            log("summary ceiling: sem_marcador antes=%d depois=%d layout=lista", tokens, tokens)
        return False
    alvos = [part for part in candidates if _stored_handoff_parts(part["text"]) is not None]
    if not alvos:
        if log is not None:
            tokens = _parts_text_tokens(parts)
            log("summary ceiling: alvo_nao_reconhecido antes=%d depois=%d layout=lista", tokens, tokens)
        return False
    summary_prefixes = (SUMMARY_PREFIX, LEGACY_SUMMARY_PREFIX, *_HISTORICAL_SUMMARY_PREFIXES)
    target = _handoff_target(parts, alvos, summary_prefixes)
    note = f" candidatas={len(alvos)}" if len(alvos) > 1 else ""

    text = target["text"]
    stored_target = _stored_handoff_parts(text)
    assert stored_target is not None
    _, lead, corpo_alvo, sep, rest = stored_target
    fixo_part = estimate_tokens_rough(lead + "\n\n" + sep + rest)
    antes = _parts_text_tokens(parts)
    outros = _parts_text_tokens_excluding(parts, target)
    corpo_min_alvo = min(estimate_tokens_rough(corpo_alvo), _MIN_HANDOFF_BODY_TOKENS)
    elididos = 0
    if outros + fixo_part + corpo_min_alvo > token_limit:
        elididos = _elide_older_handoffs(parts, alvos, target, token_limit)
        outros = _parts_text_tokens_excluding(parts, target)
    changed = elididos > 0

    if outros + fixo_part > token_limit:
        capped, meta = cap_stored_summary(text, fixo_part + _MIN_HANDOFF_BODY_TOKENS)
        target["text"] = capped
        changed = changed or capped != text
        if log is not None:
            _log_ceiling(
                log, "bloco_preservado", antes, _parts_text_tokens(parts), meta,
                token_limit, note, elididos,
            )
        return changed

    orcamento_part = token_limit - outros
    capped, meta = cap_stored_summary(text, orcamento_part)
    target["text"] = capped
    motivo = meta["motivo"]
    motivo, meta = _recut_until_fits(
        parts, target, text, fixo_part, orcamento_part, token_limit, motivo, meta,
    )
    if motivo != "bloco_preservado" and _parts_text_tokens(parts) > token_limit:
        stored = _stored_handoff_parts(target["text"])
        body_text = stored[2] if stored is not None else target["text"]
        if _split_marker_lines(body_text, SKILL_PRUNED_MARKER_PREFIX)[1]:
            motivo = "marcadores"

    if target["text"] == text:
        target["text"] = text
    else:
        changed = True
    if not changed:
        return False
    if log is not None:
        _log_ceiling(
            log, motivo, antes, _parts_text_tokens(parts), meta, token_limit, note, elididos,
        )
    return True


def cap_stored_summary(
    content: str, token_limit: int, *, log: Any = None,
) -> tuple[str, dict[str, Any]]:
    """Apply the ceiling to the whole stored handoff line, including the preserved block.

    ``content`` is what a summary carrier persists/re-injects: ``lead + summary + END_MARKER +
    preserved block``, where ``lead`` is the summary prefix (or the merged delimiter plus prefix in a
    folded tail part). In the folded layout the lead is the last delimiter before the last end marker
    (the merge writes the marker last), and any prior-context text before that delimiter is elidable
    ``pre``; there the body is cut first and ``pre`` next. The lead and the preserved block (the live
    request, after the marker) are never cut. The body is held at :data:`_MIN_HANDOFF_BODY_TOKENS`
    only while the whole line fits; otherwise it falls to whatever the ceiling leaves, even below the
    floor. The one reason allowed over the ceiling is ``bloco_preservado``: the fixed part alone
    (lead, marker and preserved block) runs past it -- at equality the ceiling still owns the body.
    A line led by the merged header but with no delimiter before the marker is not a handoff
    (``sem_lead``) and is returned untouched. Re-running is idempotent outside ``bloco_preservado``;
    there a second application drives the body to the floor and then stabilises. Returns
    ``(content, metrics)``; a line without the end marker is returned untouched.
    """
    from agent.compaction.stubs import SKILL_PRUNED_MARKER_PREFIX
    from agent.model_metadata import estimate_tokens_rough
    from session_rules.turns import (
        _MERGED_PRIOR_CONTEXT_HEADER, _MERGED_SUMMARY_DELIMITER, _SUMMARY_END_MARKER,
    )

    if _SUMMARY_END_MARKER not in content:
        return content, {"motivo": "sem_marcador"}

    antes_tok = estimate_tokens_rough(content)
    marker_re = re.compile(re.escape(SKILL_PRUNED_MARKER_PREFIX) + r"[^\]]*\]")
    original_markers = marker_re.findall(content)

    def metrics(
        new_content: str, motivo: str, handoff: str, rest_text: str, piso: bool,
    ) -> dict[str, Any]:
        preserved = bool(original_markers) and all(
            new_content.count(m) >= content.count(m) for m in set(original_markers)
        )
        return {
            "antes_tok": antes_tok,
            "depois_tok": estimate_tokens_rough(new_content),
            "handoff_tok": estimate_tokens_rough(handoff),
            "resto_tok": estimate_tokens_rough(rest_text),
            "motivo": motivo,
            "marcadores_preservados": bool(preserved and _SUMMARY_END_MARKER in new_content),
            "piso_aplicado": piso,
            "excesso_tok": max(0, estimate_tokens_rough(new_content) - token_limit),
        }

    parts = _stored_handoff_parts(content)
    if parts is None:
        if content.startswith(_MERGED_PRIOR_CONTEXT_HEADER + "\n"):
            # Led by the header but with no delimiter before the end marker: the prior-context
            # boundary that separates old context from the summary is missing, so it is not a
            # recognized handoff and there is no fixed lead to rebuild the line from. Leave it
            # untouched and report the measured shape.
            boundary = content.rfind(_SUMMARY_END_MARKER)
            rest = content[boundary + len(_SUMMARY_END_MARKER):]
            meta = metrics(content, "sem_lead", content, rest, False)
            meta["delimitadores"] = content.count(_MERGED_SUMMARY_DELIMITER)
            meta["marcadores"] = content.count(_SUMMARY_END_MARKER)
            # A ceiling log only means something when the line is over it; below the ceiling there is
            # nothing to cut and the ``sem_lead`` note would just be noise.
            if log is not None and antes_tok > token_limit:
                log(
                    "summary ceiling: motivo=sem_lead sem_delimitador antes=%d depois=%d "
                    "delimitadores=%d marcadores=%d len=%d layout=string",
                    meta["antes_tok"], meta["depois_tok"], meta["delimitadores"],
                    meta["marcadores"], len(content),
                )
            return content, meta
        head, sep, rest = content.partition(_SUMMARY_END_MARKER)
        pre, lead, body = "", "", head
    else:
        pre, lead, body, sep, rest = parts
    body = body.rstrip()

    def render(budget: int) -> tuple[str, str, bool]:
        """Cut the elidable ``(pre, body)`` to ``budget`` tokens, body first then prior context."""
        if not pre:
            body_cut, tail_cut = (
                _cap_summary_text_with_tail_meta(body, budget) if body else ("", False)
            )
            return "", body_cut, tail_cut
        body_budget = min(estimate_tokens_rough(body), max(0, budget))
        pre_budget = max(0, budget - body_budget)
        pre_cut = (
            _cap_text_preserving_markers(pre, pre_budget, SKILL_PRUNED_MARKER_PREFIX)
            if pre else ""
        )
        body_cut, tail_cut = (
            _cap_summary_text_with_tail_meta(body, body_budget) if body else ("", False)
        )
        return pre_cut, body_cut, tail_cut

    if antes_tok <= token_limit:
        return content, metrics(content, "corpo", lead + body + "\n\n" + sep, rest, False)

    fixo = estimate_tokens_rough(lead + "\n\n" + sep + rest)
    # The floor may lift the body above what the ceiling leaves only when the fixed part alone (lead,
    # marker and preserved block) is already over it. At equality the ceiling still owns the body:
    # the body falls to zero rather than a token past the ceiling.
    piso_aplicado = fixo > token_limit
    if piso_aplicado:
        # The fixed part alone already runs past the ceiling, so the overage is the preserved block's
        # and the body keeps its preferred floor (``pre``, if any, still yields: it is older context).
        pre_cut = (
            _cap_text_preserving_markers(pre, 0, SKILL_PRUNED_MARKER_PREFIX) if pre else ""
        )
        body_cut, tail_cut = (
            _cap_summary_text_with_tail_meta(body, _MIN_HANDOFF_BODY_TOKENS)
            if body else ("", False)
        )
        motivo = "bloco_preservado"
        new_content = pre_cut + lead + body_cut + "\n\n" + sep + rest
    else:
        budget = max(0, token_limit - fixo)
        pre_cut, body_cut, tail_cut = render(budget)
        motivo = "cauda_protegida" if tail_cut else "corpo"
        new_content = pre_cut + lead + body_cut + "\n\n" + sep + rest
        # Final measured check: one token of ceil()/join slack can still leave the line slightly over.
        # Re-cut with a smaller budget (at most 3 times, discounting the excess) until it fits. The
        # re-cut never goes below what it just used, so equality with the ceiling is honoured.
        for _ in range(3):
            excess = estimate_tokens_rough(new_content) - token_limit
            new_budget = max(0, budget - excess)
            if excess <= 0 or new_budget >= budget:
                break
            budget = new_budget
            pre_cut, body_cut, tail_cut = render(budget)
            if tail_cut:
                motivo = "cauda_protegida"
            new_content = pre_cut + lead + body_cut + "\n\n" + sep + rest
        # A line over the ceiling that only survives because a marker line was kept whole is
        # ``marcadores`` -- but only when a marker line is actually in the kept body.
        if (
            estimate_tokens_rough(new_content) > token_limit
            and _split_marker_lines(body_cut, SKILL_PRUNED_MARKER_PREFIX)[1]
        ):
            motivo = "marcadores"
    return new_content, metrics(
        new_content, motivo, pre_cut + lead + body_cut + "\n\n" + sep, rest, piso_aplicado,
    )


def cap_summary_to_ceiling(
    summary: str, token_limit: int, skill_names: list[str] | tuple[str, ...] = (),
) -> str:
    """Cap a finished handoff at ``token_limit`` estimated tokens, keeping tail blocks and prune markers.

    A summary already inside the ceiling is returned byte-for-byte. Otherwise the body is elided to
    head + marker + tail and the protected blocks are reattached whole; any ``[SKILL_PRUNED: ...]``
    marker the cut removed (including one only the model's own text carried) is re-injected after.
    """
    from agent.compaction.skills import _reinject_pruned_skill_markers
    from agent.compaction.stubs import _extract_pruned_skill_names
    from agent.model_metadata import estimate_tokens_rough

    if estimate_tokens_rough(summary) <= token_limit:
        return summary
    names = list(dict.fromkeys([*skill_names, *_extract_pruned_skill_names(summary)]))
    capped = _cap_summary_text(summary, token_limit)
    if not names:
        return capped
    reinjected = _reinject_pruned_skill_markers(capped, names)
    return reinjected if estimate_tokens_rough(reinjected) <= token_limit else _cap_summary_text(reinjected, token_limit)
