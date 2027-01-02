"""Work-state block carried on a kanban card: parse, select and render.

A card can carry its own work state under a ``## Estado de trabalho`` (or
``## Work state``) heading: seven fields that let a worker without any history
resume the task from the card instead of re-investigating it. This module is
pure — no DB, no network, no clock of its own (the caller passes ``now`` when a
relative stamp is needed) — so the renderer in ``kanban_db_context`` owns the
wiring and this stays unit-testable.

The newest snapshot wins: the card body is the opening post and any later
comment that *opens* with the heading is a newer snapshot written by a worker.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Mapping, Optional, Protocol, Sequence

WORK_STATE_HEADING = "## Estado de trabalho"
EN_WORK_STATE_HEADING = "## Work state"

# Canonical labels, in canonical order. Card authors may use any alias below.
CANONICAL_FIELDS: tuple[str, ...] = (
    "objetivo",
    "aceite",
    "feito",
    "próximo passo",
    "decisões aplicáveis",
    "evidências",
    "bloqueio",
)

_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "objetivo": ("objetivo", "goal", "objective"),
    "aceite": ("aceite", "acceptance", "aceite (critério)", "criterio de aceite"),
    "feito": ("feito", "done", "feito até agora"),
    "próximo passo": ("próximo passo", "proximo passo", "next step"),
    "decisões aplicáveis": ("decisões aplicáveis", "decisoes aplicaveis", "decisions", "decisões"),
    "evidências": ("evidências", "evidencias", "evidence"),
    "bloqueio": ("bloqueio", "blocker", "blocking"),
}

_EMPTY_VALUES = frozenset({"nenhum", "nenhuma", "-"})
_BULLET_RE = re.compile(r"^\s*[-*]\s+(.*)$")


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _norm(text: str) -> str:
    """Case/accents/whitespace-insensitive label key."""
    return " ".join(_strip_accents(text).lower().split()).strip()


def _alias_map() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for canonical, aliases in _FIELD_ALIASES.items():
        for alias in aliases:
            mapping[_norm(alias)] = canonical
    return mapping


_ALIASES = _alias_map()
_HEADING_KEYS = frozenset({_norm("estado de trabalho"), _norm("work state")})


def _heading_text(line: str) -> Optional[str]:
    """Return the heading body (without leading ``#``/spaces) for a heading line."""
    stripped = line.strip()
    if not stripped.startswith("#"):
        return None
    return stripped.lstrip("#").strip()


def _is_state_heading(line: str) -> bool:
    body = _heading_text(line)
    if body is None:
        return False
    normalized = _norm(body)
    return any(normalized.startswith(key) for key in _HEADING_KEYS)


def _normalize_value(raw: str) -> str:
    value = raw.strip()
    if not value or value in _EMPTY_VALUES or _norm(value) in {"nenhum", "nenhuma"}:
        return ""
    return value


@dataclass(frozen=True)
class _StateBlock:
    """The exact line span a work-state block occupies, plus its parsed fields."""

    start: int
    end: int
    fields: dict[str, str]


def _scan_work_state(lines: Sequence[str]) -> Optional[_StateBlock]:
    """Locate the first work-state block and the region ``parse_work_state`` reads.

    ``end`` is exclusive and stops at the first line that is not part of the
    block (another heading, a paragraph, an unknown bullet); trailing blank
    lines between the block and that line are included so removal does not leave
    a gap. Parsing and stripping share this one scan so they cannot diverge.
    """
    start = next((i for i, line in enumerate(lines) if _is_state_heading(line)), None)
    if start is None:
        return None

    fields: dict[str, str] = {}
    last_key: Optional[str] = None
    end = start + 1
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.strip().startswith("#"):
            break
        if not line.strip():
            continue
        bullet = _BULLET_RE.match(line)
        if bullet:
            content = bullet.group(1).strip()
            label, sep, value = content.partition(":")
            key = _ALIASES.get(_norm(label)) if sep else None
            if key is None:
                break
            fields[key] = _normalize_value(value)
            last_key = key
            end = index + 1
            continue
        if line[:1].isspace() and last_key is not None:
            fields[last_key] = f"{fields[last_key]}\n{line.strip()}".strip()
            end = index + 1
            continue
        break
    while end < len(lines) and not lines[end].strip():
        end += 1
    return _StateBlock(start=start, end=end, fields=fields)


def parse_work_state(text: str) -> Optional[dict[str, str]]:
    """Parse the work-state block out of ``text``.

    ``None`` when there is no state heading at all. Otherwise a dict keyed by
    canonical label holding only the fields present; a present-but-empty field
    (``nenhum``/``nenhuma``/``-``) is stored as ``""`` so the renderer can tell
    it from an absent field. Unknown labels end the block and are ignored.
    """
    if not text:
        return None
    block = _scan_work_state(text.splitlines())
    return None if block is None else block.fields


def strip_work_state(text: Optional[str]) -> str:
    """Return ``text`` with its first work-state block removed.

    Only the region ``parse_work_state`` consumes is removed; text that is not
    part of the block (a paragraph after it, another section) stays intact and
    in order. Used by the context renderer so a body that carries state does not
    repeat it under ``## Body`` (the state section is its single rendering).
    """
    if not text:
        return text or ""
    lines = text.splitlines()
    block = _scan_work_state(lines)
    if block is None:
        return text
    remaining = lines[:block.start] + lines[block.end:]
    return "\n".join(remaining).strip("\n")


def missing_fields(state: Mapping[str, str]) -> list[str]:
    """Canonical labels absent from ``state``, in canonical order."""
    fields = state.fields if isinstance(state, WorkState) else state
    return [label for label in CANONICAL_FIELDS if label not in fields]


def is_state_comment(text: str) -> bool:
    """True when ``text`` opens with the work-state heading (a worker snapshot)."""
    if not text:
        return False
    for line in text.lstrip().splitlines():
        if line.strip():
            return _is_state_heading(line)
    return False


@dataclass(frozen=True)
class WorkState:
    fields: dict[str, str]
    source: str  # "body" | "comment"
    author: Optional[str] = None
    written_at: Optional[int] = None


class CommentLike(Protocol):
    """Structural view of a ``kanban_db.Comment`` (this module imports no DB code)."""

    body: str
    author: str
    created_at: int


def find_work_state(body: Optional[str], comments: Sequence[CommentLike]) -> Optional[WorkState]:
    """Newest snapshot wins (body loses ties: it is the opening post)."""
    best: Optional[WorkState] = None
    body_fields = parse_work_state(body) if body else None
    if body_fields is not None:
        best = WorkState(fields=body_fields, source="body", author=None, written_at=None)
    for comment in comments:
        if not is_state_comment(comment.body):
            continue
        candidate_fields = parse_work_state(comment.body)
        if candidate_fields is None:
            continue
        candidate = WorkState(
            fields=candidate_fields,
            source="comment",
            author=comment.author,
            written_at=comment.created_at,
        )
        if best is None or best.written_at is None or (
            candidate.written_at is not None and candidate.written_at >= best.written_at
        ):
            best = candidate
    return best


def render_work_state(state: WorkState, missing: Sequence[str]) -> list[str]:
    """Deterministic markdown lines for the seven fields (caller appends them)."""
    lines: list[str] = []
    for label in CANONICAL_FIELDS:
        if label in state.fields:
            value = state.fields[label]
            lines.append(f"- {label}: {value if value else '(vazio)'}")
        else:
            lines.append(f"- {label}: (ausente)")
    if missing:
        names = ", ".join(missing)
        lines.append("")
        lines.append(
            f"campo ausente do snapshot: {names} — "
            "se você é o worker, preencha no próximo snapshot."
        )
    return lines
