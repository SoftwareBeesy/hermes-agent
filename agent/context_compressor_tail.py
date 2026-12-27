"""ContextCompressor's tail helpers: lean-mode tool-result demotion, summary-input stubs and ceiling cap, and the
Skill Safety Rule the compaction handoff carries whenever its transcript holds a skill prune marker."""

from __future__ import annotations

import re
from typing import Any

# Demote tool results older than the newest N rounds so the tail budget binds
# (the tool-group alignment floor otherwise keeps ~32K of tool output alive).
_LEAN_TAIL_KEEP_TOOL_ROUNDS = 6
_LEAN_TAIL_DEMOTE_MIN_CHARS = 1_500

_PATH_MENTION_RE = re.compile(r"(?:/|~/?|[A-Za-z]:\\)[^\s`'\")\]}<>]+")


def _dedupe_append(items: list[str], value: str, *, limit: int) -> None:
    value = value.strip()
    if value and value not in items and len(items) < limit:
        items.append(value)


def _collect_path_mentions(text: str, relevant_files: list[str], *, limit: int = 12) -> None:
    for match in _PATH_MENTION_RE.findall(text):
        _dedupe_append(relevant_files, match.rstrip(".,:;"), limit=limit)


def _collect_paths_from_jsonish(obj: Any, relevant_files: list[str]) -> None:
    """Harvest path-like values (known keys + inline mentions) from parsed tool arguments."""
    if isinstance(obj, dict):
        for key, val in obj.items():
            if key in {"path", "workdir", "file_path", "output_path"} and isinstance(val, str):
                _dedupe_append(relevant_files, val, limit=12)
            _collect_paths_from_jsonish(val, relevant_files)
    elif isinstance(obj, list):
        for val in obj:
            _collect_paths_from_jsonish(val, relevant_files)
    elif isinstance(obj, str):
        _collect_path_mentions(obj, relevant_files)


# Matches what ``_lean_recovery_stub`` emits, so later passes treat a demoted row as already summarised: with a session
# id and a reload marker the stub can pass the Phase-1 prune floor, and re-summarising it would drop both pointers.
_DEMOTED_STUB_RE = re.compile(r"\[[^\s\]]* output demoted at compaction — [\d,]+ chars preserved in session history\.")

# :func:`lean_tail_budget`: the lean tail never claims more than this share of the trigger. A configured
# ``threshold_tokens`` (or aux summariser ceiling) far below the window left the 10K floor at 83% of a 12K trigger, and
# the 2.5%-of-window term at 216% of it on a 1M window, so head + summary + tail stayed over threshold and every pre-API
# pass refused as "would grow" (the window-side twin is ``TAIL_MAX_CONTEXT_FRACTION``).
TAIL_MAX_THRESHOLD_FRACTION = 0.50


def lean_tail_budget(context_length: int, threshold_tokens: int) -> int:
    """Lean-mode tail selection budget: 2.5% of the window clamped to the 10K floor / 25K cap, then held to
    :data:`TAIL_MAX_THRESHOLD_FRACTION` of the trigger. At or below ``_MIN_SUMMARY_TOKENS`` the summary alone fills
    the trigger, so no tail leaves room under it and only the floor is held: trimming the recency window there
    would lose context without ending the loop."""
    from agent.context_compressor import _MIN_SUMMARY_TOKENS, LEAN_TAIL_CAP_TOKENS, LEAN_TAIL_FLOOR_TOKENS
    floor, window_term = LEAN_TAIL_FLOOR_TOKENS, min(LEAN_TAIL_CAP_TOKENS, int(context_length * 0.025))
    if threshold_tokens > 0:
        share = int(threshold_tokens * TAIL_MAX_THRESHOLD_FRACTION)
        floor = min(floor, share)
        if threshold_tokens > _MIN_SUMMARY_TOKENS:
            window_term = min(window_term, share)
    return max(floor, window_term)


def is_demoted_stub(content: str) -> bool:
    """True for a tail tool result already replaced by ``_lean_recovery_stub`` (plus an optional reload marker),
    or for a prune stub naming its archived original (re-summarizing it would drop the only pointer back)."""
    from tools.tool_result_storage import has_archive_pointer
    return len(content) < 1_000 and _DEMOTED_STUB_RE.match(content) is not None or has_archive_pointer(content)


def _lean_recovery_stub(tool_name: str, content_len: int, session_id: str) -> str:
    """One-line replacement for a demoted tail tool result."""
    # Search defaults to user/assistant rows, so demoted tool output needs an explicit tool filter.
    hint = (f" Recover with session_search(query=..., session_id='{session_id}', role_filter='tool', detail='full')"
            if session_id else "")
    return (
        f"[{tool_name or 'tool'} output demoted at compaction — {content_len:,} "
        f"chars preserved in session history.{hint}]"
    )


def summary_input_tool_stub(tool_name: str, tool_args: str, content: str) -> str | None:
    """One-line stub for a bulky tool result on its way into the summarizer, else None.

    Only ``skill_view`` bodies, ``search_files`` results and ``read_file`` *directory listings* qualify:
    each is reproducible with one call, so its full body is prompt weight without being summary
    substance. A ``read_file`` of a real file stays whole (its content may be what the summary must
    carry), as do failures, already-demoted stubs, and anything under the demotion floor. The skill
    stub keeps the canonical reload marker so :func:`_collect_ghosted_skill_names` still finds the name.
    """
    from agent.context_compressor import (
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
    from agent.context_compressor import (
        _LEAN_ANCHOR_HEADING, _LEAN_RECOVERY_HEADING, _LEAN_USER_MESSAGES_HEADING,
        _PRUNED_SKILLS_SECTION_HEADING,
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
    from agent.compression_marker import ELISION_MARKER_MAX_LEN, elide_middle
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
    from agent.compression_marker import ELISION_MARKER_MAX_LEN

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
    from agent.compression_marker import ELISION_MARKER_MAX_LEN, elide_middle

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
    from agent.compression_marker import ELISION_MARKER_MAX_LEN, elide_middle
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
    from agent.context_compressor import SKILL_PRUNED_MARKER_PREFIX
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
    from agent.context_compressor import COMPRESSED_SUMMARY_METADATA_KEY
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
    from agent.context_compressor import (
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
    from agent.context_compressor import (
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
    from agent.context_compressor import (
        LEGACY_SUMMARY_PREFIX, SKILL_PRUNED_MARKER_PREFIX, SUMMARY_PREFIX, _HISTORICAL_SUMMARY_PREFIXES,
    )
    from agent.model_metadata import estimate_tokens_rough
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
    if len(alvos) == 1:
        target = alvos[0]
    elif alvos[0] is parts[0] and alvos[0]["text"].startswith(summary_prefixes):
        # The merge put the summary first (``force_user_leading``); only then is the first part the
        # newest handoff. A header-led first part is an older folded handoff, so the newest ends the line.
        target = alvos[0]
    else:
        target = alvos[-1]
    note = f" candidatas={len(alvos)}" if len(alvos) > 1 else ""

    text = target["text"]
    _, lead, corpo_alvo, sep, rest = _stored_handoff_parts(text)
    fixo_part = estimate_tokens_rough(lead + "\n\n" + sep + rest)
    antes = _parts_text_tokens(parts)
    changed = False
    elididos = 0

    outros = _parts_text_tokens_excluding(parts, target)
    corpo_min_alvo = min(estimate_tokens_rough(corpo_alvo), _MIN_HANDOFF_BODY_TOKENS)
    if outros + fixo_part + corpo_min_alvo > token_limit:
        # The target's own fixed lead, its minimum body, and the other parts already fill the
        # ceiling. Before that is declared the live request, elide the elidable context: every
        # *other* recognized handoff is capped to what the remaining parts leave, never below its own
        # fixed lead, from the oldest to the newest; the target (newest) is never elided. The total is
        # re-measured after each cut, so only as many old handoffs shrink as the line needs.
        ordem = list(reversed(alvos)) if len(alvos) > 1 and target is alvos[0] else alvos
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
                changed = True
                elididos += 1
        outros = _parts_text_tokens_excluding(parts, target)

    if outros + fixo_part > token_limit:
        # After every other handoff sits at its floor, the rest is the live request: it wins, the
        # body drops to the minimum, and the measured reason is ``bloco_preservado``.
        capped, meta = cap_stored_summary(text, fixo_part + _MIN_HANDOFF_BODY_TOKENS)
        motivo = "bloco_preservado"
        target["text"] = capped
        changed = changed or capped != text
        if log is not None:
            depois = _parts_text_tokens(parts)
            log(
                "summary ceiling: motivo=%s antes=%d depois=%d handoff=%d resto=%d marcadores=%s excesso=%d layout=lista%s elididos=%d",
                motivo, antes, depois, meta["handoff_tok"], meta["resto_tok"],
                meta["marcadores_preservados"], max(0, depois - token_limit), note, elididos,
            )
        return changed

    orcamento_part = token_limit - outros
    capped, meta = cap_stored_summary(text, orcamento_part)
    target["text"] = capped
    motivo = meta["motivo"]
    # Join/ceil rounding can leave the measured line a token over; recut the marker part until the
    # whole line fits. The re-cut never goes below the part's own fixed lead (that would fabricate
    # ``bloco_preservado``) but does allow equality with it, so the ceiling still owns the body.
    budget = orcamento_part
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
        depois = _parts_text_tokens(parts)
        log(
            "summary ceiling: motivo=%s antes=%d depois=%d handoff=%d resto=%d marcadores=%s excesso=%d layout=lista%s elididos=%d",
            motivo, antes, depois, meta["handoff_tok"], meta["resto_tok"],
            meta["marcadores_preservados"], max(0, depois - token_limit), note, elididos,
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
    from agent.context_compressor import SKILL_PRUNED_MARKER_PREFIX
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
    from agent.context_compressor import _extract_pruned_skill_names, _reinject_pruned_skill_markers
    from agent.model_metadata import estimate_tokens_rough

    if estimate_tokens_rough(summary) <= token_limit:
        return summary
    names = list(dict.fromkeys([*skill_names, *_extract_pruned_skill_names(summary)]))
    capped = _cap_summary_text(summary, token_limit)
    if not names:
        return capped
    reinjected = _reinject_pruned_skill_markers(capped, names)
    return reinjected if estimate_tokens_rough(reinjected) <= token_limit else _cap_summary_text(reinjected, token_limit)


def skill_view_names_by_call_id(messages: list[dict[str, Any]]) -> dict[str, str]:
    """Map each ``skill_view`` tool-call id to the skill name it loaded."""
    from agent.context_compressor import _json_dict, _tc_get

    names: dict[str, str] = {}
    for msg in messages:
        if msg.get("role") != "assistant":
            continue
        for tc in msg.get("tool_calls") or []:
            fn = _tc_get(tc, "function", {})
            skill = _json_dict(_tc_get(fn, "arguments")).get("name") if _tc_get(fn, "name") == "skill_view" else None
            if isinstance(skill, str) and skill:
                names[str(_tc_get(tc, "id") or "")] = skill
    return names


def demote_stale_tail_tools(
    messages: list[dict[str, Any]], tail_start: int, session_id: str,
) -> tuple[list[dict[str, Any]], int]:
    """Demote tail tool results older than the newest ``_LEAN_TAIL_KEEP_TOOL_ROUNDS`` rounds to recovery stubs;
    skill-marker rows untouched. A demoted ``skill_view`` body carries the canonical reload marker, as its
    Phase-1 stub does, so the model does not act on instructions it no longer has (#32106). On the local backend
    each demoted original is archived and its stub names the file (a failed write keeps that row whole). Returns
    a new list (untouched rows shared, demoted copied) and the number of rows demoted."""
    from agent.context_compressor import (
        SKILL_PRUNED_MARKER_PREFIX, _is_summary_stub, _result_failure_suffix, _rewritten, _skill_pruned_marker,
    )

    rounds_seen = 0
    protected: set[int] = set()
    prev_idx = None
    for i in (i for i in range(len(messages) - 1, tail_start - 1, -1) if messages[i].get("role") == "tool"):
        rounds_seen += prev_idx is None or prev_idx - i > 1
        prev_idx = i
        if rounds_seen > _LEAN_TAIL_KEEP_TOOL_ROUNDS:
            break
        protected.add(i)
    result = list(messages)
    demoted = 0
    skills: dict[str, str] | None = None
    for i in range(tail_start, len(messages)):
        msg = messages[i]
        content = msg.get("content")
        if msg.get("role") != "tool" or i in protected or not isinstance(content, str):
            continue
        if len(content) < _LEAN_TAIL_DEMOTE_MIN_CHARS or SKILL_PRUNED_MARKER_PREFIX in content or _is_summary_stub(content):
            continue
        stub = _lean_recovery_stub(msg.get("tool_name") or "", len(content), session_id)
        skills = skill_view_names_by_call_id(messages) if skills is None else skills
        if (skill := skills.get(str(msg.get("tool_call_id") or ""))) and not _result_failure_suffix(content):
            stub += " " + _skill_pruned_marker(skill)
        result[i] = _rewritten(msg, stub)
        demoted += 1
    if demoted:  # the demoted originals are saved and named like the window's prune stubs
        from tools.tool_result_storage import archive_compaction_drops

        result, _, kept = archive_compaction_drops(messages, result, session_id)
        demoted -= kept
    return result, demoted


# Sent only where ``[SKILL_PRUNED:`` markers exist — after a compaction, riding its handoff — rather than in every
# fresh session's system prompt; adding it to a compacted transcript is the one sanctioned cache break.
SKILL_SAFETY_HEADING = "## Skill Safety Rule"
SKILL_SAFETY_RULE = (
    f"{SKILL_SAFETY_HEADING}\n"
    "A skill placeholder containing `[SKILL_PRUNED]` lost its content in context compression and is inaccessible — "
    "reload it with skill_view(name='...') before acting on anything that depends on it. After reloading, ignore any "
    "remaining `[SKILL_PRUNED]` markers for that same skill; they are historical artifacts of earlier compactions."
)


def native_anthropic_tail_prices(compressor: Any):
    """Tail prices ``messages -> [tokens per row]`` on a preserved-thinking native Anthropic route, else
    None. That route replays exactly the projected carriers minus this session's rejected signatures —
    what the preflight estimate prices — never the canonical ``reasoning`` keys. Priced over the whole
    list: whether a row's signed thinking survives conversion depends on its neighbours."""
    from agent.anthropic_thinking_policy import native_anthropic_preserves_prior_thinking

    if (getattr(compressor, "api_mode", "") or "") != "anthropic_messages" or not native_anthropic_preserves_prior_thinking(
        getattr(compressor, "base_url", ""), getattr(compressor, "model", "")
    ):
        return None
    from agent.anthropic_thinking_replay import session_rejected_thinking, strip_rejected_thinking
    from agent.context_compressor import _estimate_msg_budget_tokens
    from agent.message_sanitization import native_anthropic_row_costs

    rejected = session_rejected_thinking(
        compressor, getattr(compressor, "_session_db", None), getattr(compressor, "_session_id", ""),
        persistence=getattr(compressor, "_persistence", None),
    )

    def prices(messages: list[dict[str, Any]]) -> list[int]:
        request_copies = [dict(m) if isinstance(m, dict) else m for m in messages]
        if rejected:
            for copy in request_copies:
                strip_rejected_thinking(copy, rejected)
        return [
            _estimate_msg_budget_tokens(shadow) + thinking if isinstance(shadow, dict) else 0
            for shadow, thinking in native_anthropic_row_costs(request_copies)
        ]

    return prices


def tail_cut_pricer(compressor: Any, messages: list[dict[str, Any]], head_end: int):
    """Tail-cut walk price ``index -> tokens`` in which rows at or before the newest handoff cost nothing.

    The handoff scan folds every row up to the newest in-transcript handoff into the summary window (the tail starts
    past it), so none of them can stay in the protected tail. Charging them let the handoff row alone break the soft
    ceiling: the walk stopped on it, the window held only that handoff, and compress() returned the
    ``empty_post_handoff_window`` no-op at every trigger while the session grew past its window."""
    price = compressor._tail_row_pricer(messages)
    newest = next(
        (i for i in range(len(messages) - 1, head_end - 1, -1) if compressor._is_context_summary_message(messages[i])), -1,
    )
    return price if newest < 0 else (lambda i: 0 if i <= newest else price(i))


def tail_cut_progress_floor(compressor: Any, messages: list[dict[str, Any]], head_end: int, cut_idx: int) -> int:
    """Lowest tail cut that leaves the summary window a row the handoff scan keeps.

    The scan drops standalone handoff rows from the window, so when every row before the cut (and up to the newest
    handoff) is a handoff, the planned window is empty and compress() no-ops with ``empty_post_handoff_window``. That
    happens when the cut lands inside the tool group right after the handoff and is aligned back onto the group's
    assistant. The floor then moves past that group, unless doing so would take the newest row or the active user
    request out of the tail; those cases keep the old ``head_end + 1`` floor. ``_compress_window``'s
    assistant/tool bridge before the active request obeys the same floor, so the two never disagree: when the floor
    sits on the active request, the summary merges into that row instead of the bridge emptying the window."""
    floor = head_end + 1
    newest = next(
        (i for i in range(len(messages) - 1, head_end - 1, -1) if compressor._is_context_summary_message(messages[i])), -1,
    )
    if newest < 0 or not all(map(compressor._is_context_summary_message, messages[head_end:max(cut_idx, newest + 1)])):
        return floor
    raised = compressor._align_boundary_forward(messages, newest + 2)
    last_user = compressor._find_last_user_message_idx(messages, newest + 1)
    return floor if raised >= len(messages) or 0 <= last_user < raised else raised


def with_skill_safety_rule(
    summary: str, head: list[dict[str, Any]], tail: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """``(summary, head, tail)`` carrying :data:`SKILL_SAFETY_RULE` exactly once when the summary or a kept row holds a
    prune marker (summary-side ``## Pruned Skills`` markers, Phase-1 and lean-demoted ``skill_view`` stubs). A kept
    prune-only stub's copy (:func:`with_pruned_row_skill_safety_rule`) moves onto the handoff: compaction is the
    sanctioned rewrite, and the token-budget tail often keeps a stub the count-protected prune-only tail ruled."""
    from agent.context_compressor import SKILL_PRUNED_MARKER_PREFIX
    from session_rules.turns import _content_text_for_contains

    def unruled(rows):
        return [{**m, "content": without_skill_safety_rule(m["content"])}
                if isinstance(m, dict) and m.get("role") != "system" and isinstance(m.get("content"), str)
                and SKILL_SAFETY_RULE in m["content"] else m for m in rows]

    head, tail = unruled(head), unruled(tail)
    texts = (summary, *(_content_text_for_contains(m.get("content")) for m in (*head, *tail) if isinstance(m, dict)))
    if any(SKILL_SAFETY_RULE in text for text in texts) or not any(SKILL_PRUNED_MARKER_PREFIX in t for t in texts):
        return summary, head, tail
    return f"{summary}{_SKILL_SAFETY_SUFFIX}", head, tail


_SKILL_SAFETY_SUFFIX = f"\n\n{SKILL_SAFETY_RULE}"


def without_skill_safety_rule(content: str) -> str:
    """*content* minus an attached :data:`SKILL_SAFETY_RULE` (a ruled prune stub is still a stub)."""
    return content.replace(_SKILL_SAFETY_SUFFIX, "")


def elide_keeping_skill_safety_rule(content: str, limit: int) -> str:
    """``elide(content, limit)`` that keeps an attached rule: the head-only cut would drop it from a long handoff
    while marker rows beside it survive (anti-growth salvage)."""
    from agent.compression_marker import elide
    if SKILL_SAFETY_RULE not in content:
        return elide(content, limit)
    return elide(without_skill_safety_rule(content), limit - len(_SKILL_SAFETY_SUFFIX)) + _SKILL_SAFETY_SUFFIX


def with_pruned_row_skill_safety_rule(original: list[dict[str, Any]], pruned: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """*pruned* (a prune-only rewrite of *original*) with the rule on the first row it turned into a prune marker,
    when no row carries the rule yet: prune-only has no handoff for :func:`with_skill_safety_rule` to ride."""
    from agent.context_compressor import SKILL_PRUNED_MARKER_PREFIX
    from session_rules.turns import _content_text_for_contains
    if any(SKILL_SAFETY_RULE in _content_text_for_contains(m.get("content")) for m in pruned if isinstance(m, dict)):
        return pruned
    for i, (before, after) in enumerate(zip(original, pruned)):
        content = after.get("content") if isinstance(after, dict) else None
        if isinstance(content, str) and SKILL_PRUNED_MARKER_PREFIX in content and content != before.get("content"):
            return [*pruned[:i], {**after, "content": content + _SKILL_SAFETY_SUFFIX}, *pruned[i + 1:]]
    return pruned
