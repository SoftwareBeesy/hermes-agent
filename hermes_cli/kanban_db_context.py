"""Worker-context rendering for ``build_worker_context``: the capped markdown sections a spawned
worker reads about its task (header, attachments, prior attempts, parent handoffs, role
history, comments).

Split out of ``hermes_cli.kanban_db``; origin-resident helpers are reached late-bound via
``_kb`` so monkeypatching ``kanban_db.<name>`` keeps working.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from typing import TYPE_CHECKING, Any, Optional

import hermes_cli.kanban_db as _kb
from hermes_cli.kanban_work_state import (
    WORK_STATE_HEADING,
    WorkState,
    find_work_state,
    missing_fields,
    is_state_comment,
    render_work_state,
    strip_work_state,
)

if TYPE_CHECKING:
    from hermes_cli.kanban_db import Attachment, Comment, Task

# render_worker_context() renders every field whole. Only a context over the tool-result limit is rendered
# again with the per-field caps below, sized for a ~100k-char prompt with headroom.
_CTX_MAX_PRIOR_ATTEMPTS = 10      # most recent N prior runs shown in full
_CTX_MAX_COMMENTS       = 30      # most recent N comments shown in full
_CTX_MAX_FIELD_BYTES    = 4 * 1024   # per summary/error/metadata/result
_CTX_MAX_BODY_BYTES     = 8 * 1024   # per task.body (opening post)
_CTX_MAX_COMMENT_BYTES  = 2 * 1024   # per comment
_CTX_MAX_WORK_STATE_BYTES = 2 * 1024  # per work-state field


def _relative_age(ts: Optional[int], now: Optional[int] = None) -> str:
    """``just now`` / ``18h ago`` / ``3d ago``; "" for a missing/invalid ts. An LLM
    reads a bare absolute timestamp as current fact — the relative age is what
    prompts a worker to re-verify stale sibling work."""
    try:
        ts = int(ts)
    except (TypeError, ValueError):
        return ""
    if now is None:
        now = int(time.time())
    delta = now - ts
    if delta < 60:  # includes negative = clock skew across machines; never claim "in the future"
        return "just now"
    if delta < 3600:
        return f"{delta // 60}m ago"
    if delta < 86400:
        return f"{delta // 3600}h ago"
    return f"{delta // 86400}d ago"


def _ctx_cap(s: Optional[str], task_id: str, capped: bool, limit: int = _CTX_MAX_FIELD_BYTES) -> str:
    """``s`` whole, or when the context is ``capped`` its first ``limit`` chars and how to get the rest:
    ``kanban_show`` returns the body, comments and runs of a task uncut."""
    if not s:
        return ""
    s = s.strip()
    if not capped or len(s) <= limit:
        return s
    return s[:limit] + f'… [truncated, {len(s) - limit} chars omitted; kanban_show(task_id="{task_id}") has the full text]'


def _ctx_stamp(ts: int, now: int) -> str:
    """``YYYY-MM-DD HH:MM`` plus a relative age when one is available."""
    disp = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
    age = _relative_age(ts, now)
    return f"{disp}, {age}" if age else disp


def _ctx_metadata_line(metadata: Any, task_id: str, capped: bool) -> Optional[str]:
    if not metadata:
        return None
    try:
        text = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
        return f"_metadata_: `{_ctx_cap(text, task_id, capped)}`"
    except Exception:
        return None


def _ctx_tail(items: list, cap: int, noun: str) -> tuple[list, Optional[str]]:
    """Keep the newest ``cap`` items; describe the omitted head, if any."""
    omitted = max(0, len(items) - cap)
    if not omitted:
        return items, None
    return items[-cap:], (
        f"_({omitted} earlier {noun}{'s' if omitted != 1 else ''} "
        f"omitted; showing most recent {cap})_"
    )


def _ctx_header(lines: list[str], task: Task, capped: bool) -> None:
    lines.append(f"# Kanban task {task.id}: {task.title}")
    lines.append("")
    lines.append(f"Assignee: {task.assignee or '(unassigned)'}")
    lines.append(f"Status:   {task.status}")
    if task.tenant:
        lines.append(f"Tenant:   {task.tenant}")
    lines.append(f"Workspace: {task.workspace_kind} @ {task.workspace_path or '(unresolved)'}")
    if task.max_runtime_seconds is not None:
        terminal_timeout = _kb._worker_terminal_timeout_env(
            task.max_runtime_seconds, os.environ.get("TERMINAL_TIMEOUT"),
        )
        effective_terminal_timeout = terminal_timeout or os.environ.get("TERMINAL_TIMEOUT")
        lines.append(f"Max runtime: {task.max_runtime_seconds}s")
        if effective_terminal_timeout:
            lines.append(f"Terminal timeout: {effective_terminal_timeout}s")
    if task.branch_name:
        lines.append(f"Branch:   {task.branch_name}")
    lines.append("")


def _ctx_body(lines: list[str], task: Task, capped: bool) -> None:
    # A body-carried work-state block is rendered by _ctx_work_state, not here, so
    # the newest snapshot is not duplicated (or contradicted) under ## Body.
    body = strip_work_state(task.body)
    if body.strip():
        lines.append("## Body")
        lines.append(_ctx_cap(body, task.id, capped, _CTX_MAX_BODY_BYTES))
        lines.append("")


def _ctx_work_state(lines: list[str], task: Task, comments: list[Comment], now: int,
                    capped: bool) -> None:
    """Render the card's own work state so a resuming worker reads it first.

    Silent when the card carries no state (body or snapshot comment), so an old
    card keeps exactly today's text. The newest snapshot wins; the caller filters
    snapshot comments out of the comment thread so this section is their only
    rendering.
    """
    state = find_work_state(task.body, comments)
    if state is None:
        return
    missing = missing_fields(state.fields)
    # The literal heading is what the protocol tells workers to write, so a
    # worker that copies this section back as a comment is still parseable; the
    # "read before any tool" hint and the source stamp live after the fields so
    # they never sit between the heading and the block parser's fields.
    lines.append(WORK_STATE_HEADING)
    lines.append("")
    rendered = WorkState(
        fields={
            key: (_ctx_cap(value, task.id, capped, _CTX_MAX_WORK_STATE_BYTES) if value else value)
            for key, value in state.fields.items()
        },
        source=state.source,
        author=state.author,
        written_at=state.written_at,
    )
    lines.extend(render_work_state(rendered, missing))
    lines.append("")
    if state.source == "body":
        lines.append("fonte: corpo do card")
    else:
        author = (state.author or "").replace("`", "")
        age = _relative_age(state.written_at, now)
        stamp = f" em {age}" if age else ""
        lines.append(f"fonte: comentário de `{author}`{stamp}")
    lines.append("")
    lines.append("(leia antes de qualquer ferramenta)")
    lines.append("")


def _ctx_attachments(lines: list[str], attachments: list[Attachment]) -> None:
    """Absolute on-disk paths so the worker's file tools read them directly
    (remote terminal backends need the attachments dir mounted)."""
    if not attachments:
        return
    lines.append("## Attachments")
    lines.append(
        "Files attached to this task. Read them with the file/terminal "
        "tools at the absolute paths below:"
    )
    for att in attachments:
        size_kb = max(1, (att.size + 1023) // 1024) if att.size else 0
        size_str = f", {size_kb} KB" if size_kb else ""
        ctype = f", {att.content_type}" if att.content_type else ""
        lines.append(f"- `{att.filename}`{ctype}{size_str} → `{att.stored_path}`")
    lines.append("")


def _ctx_death_age(ts: Optional[int], now: int) -> str:
    """``há 2 h 47`` / ``há 47 min`` — how long ago the attempt died."""
    try:
        seconds = max(0, int(now) - int(ts))
    except (TypeError, ValueError):
        return ""
    hours, remainder = divmod(seconds, 3600)
    minutes = remainder // 60
    return f"há {hours} h {minutes}" if hours else f"há {minutes} min"


def _ctx_death_line(run, now: int) -> Optional[str]:
    """``- morreu antes por: … (exit N, first error) — há …`` for a dead attempt.

    The next worker must know the previous attempt did not finish normally; the
    cause is what keeps it from repeating the same path."""
    cause = getattr(run, "death_cause", None)
    if not cause:
        return None
    meta = run.metadata if isinstance(run.metadata, dict) else {}
    detail = f"exit {meta['exit_code']}, " if meta.get("exit_code") is not None else ""
    first_error = (run.error or "").strip().splitlines()
    if first_error:
        detail += first_error[0][:160]
    detail = detail.rstrip(", ")
    line = f"- morreu antes por: {cause}" + (f" ({detail})" if detail else "")
    age = _ctx_death_age(run.ended_at or run.started_at, now)
    return f"{line} — {age}" if age else line


def _ctx_prior_attempts(lines: list[str], conn: sqlite3.Connection, task_id: str, now: int, capped: bool) -> None:
    """Closed runs on this task (the active run is this worker), newest
    ``_CTX_MAX_PRIOR_ATTEMPTS`` in full, older ones as a one-line marker."""
    all_prior = [r for r in _kb.list_runs(conn, task_id) if r.ended_at is not None]
    shown, omitted_note = _ctx_tail(all_prior, _CTX_MAX_PRIOR_ATTEMPTS, "attempt")
    if not shown:
        return
    first_shown_idx = len(all_prior) - len(shown) + 1
    lines.append("## Prior attempts on this task")
    if omitted_note:
        lines.append(omitted_note)
    for offset, run in enumerate(shown):
        profile = run.profile or "(unknown)"
        outcome = run.outcome or run.status
        lines.append(
            f"### Attempt {first_shown_idx + offset} — {outcome} ({profile}, {_ctx_stamp(run.started_at, now)})"
        )
        if run.summary and run.summary.strip():
            lines.append(_ctx_cap(run.summary, task_id, capped))
        if run.error and run.error.strip():
            lines.append(f"_error_: {_ctx_cap(run.error, task_id, capped)}")
        death_line = _ctx_death_line(run, now)
        if death_line:
            lines.append(death_line)
        meta_line = _ctx_metadata_line(run.metadata, task_id, capped)
        if meta_line:
            lines.append(meta_line)
        lines.append("")


def _ctx_parent_results(lines: list[str], conn: sqlite3.Connection, task_id: str, now: int, capped: bool) -> None:
    """Done-parent handoffs: newest ``completed`` run's summary+metadata,
    falling back to ``task.result`` for pre-runs-table data. Stamped with a
    relative age so the worker re-verifies stale upstream results."""
    parent_rows = conn.execute(
        "SELECT parent_id FROM task_links WHERE child_id = ? ORDER BY parent_id", (task_id,),
    ).fetchall()
    wrote_header = False
    for pid in (r["parent_id"] for r in parent_rows):
        pt = _kb.get_task(conn, pid)
        if not pt or pt.status != "done":
            continue
        runs = [r for r in _kb.list_runs(conn, pid) if r.outcome == "completed"]
        runs.sort(key=lambda r: r.started_at, reverse=True)
        run = runs[0] if runs else None
        if not wrote_header:
            lines.append("## Parent task results")
            lines.append(
                "_Handoffs from upstream tasks, captured when each parent "
                "completed (see age below). These are point-in-time "
                "snapshots, not live state — if a result drives your "
                "current work and it's not recent, re-verify against the "
                "source before acting on it as current._"
            )
            wrote_header = True
        done_ts = run.ended_at if run is not None and run.ended_at else (pt.completed_at or None)
        age = _relative_age(done_ts, now)
        lines.append(f"### {pid}" + (f" (completed {age})" if age else ""))
        if run is not None and run.summary and run.summary.strip():
            lines.append(_ctx_cap(run.summary, pid, capped))
        elif pt.result:
            lines.append(_ctx_cap(pt.result, pid, capped))
        else:
            lines.append("(no result recorded)")
        meta_line = _ctx_metadata_line(run.metadata, pid, capped) if run is not None else None
        if meta_line:
            lines.append(meta_line)
        lines.append("")


def _ctx_role_history(lines: list[str], conn: sqlite3.Connection, task: Task, now: int) -> None:
    """The assignee's 5 most recent completed runs on OTHER tasks — implicit
    role continuity without wiring anything into SOUL.md / MEMORY.md."""
    if not task.assignee:
        return
    role_rows = conn.execute(
        "SELECT t.id, t.title, r.summary, r.ended_at "
        "FROM task_runs r JOIN tasks t ON r.task_id = t.id "
        "WHERE r.profile = ? AND r.task_id != ? "
        "  AND r.outcome = 'completed' "
        "ORDER BY r.ended_at DESC LIMIT 5", (task.assignee, task.id),
    ).fetchall()
    if not role_rows:
        return
    lines.append(f"## Recent work by @{task.assignee}")
    for row in role_rows:
        first = _kb._first_line(row["summary"], 200) or "(no summary)"
        lines.append(
            f"- {row['id']} — {row['title']} ({_ctx_stamp(_kb._to_epoch(row['ended_at']) or 0, now)}): {first}"
        )
    lines.append("")


def _ctx_comments(lines: list[str], comments: list[Comment], task_id: str, now: int, capped: bool) -> None:
    """Newest ``_CTX_MAX_COMMENTS`` comments. The explicit "comment from
    worker" framing stops an operator-controlled HERMES_PROFILE like
    "hermes-system" being read as a system directive above an
    attacker-influenceable body (defense-in-depth)."""
    shown, omitted_note = _ctx_tail(comments, _CTX_MAX_COMMENTS, "comment")
    if not shown:
        return
    lines.append("## Comment thread")
    if omitted_note:
        lines.append(omitted_note)
    for c in shown:
        # Render author with explicit "comment from worker" framing so operator-controlled HERMES_PROFILE
        # values like "hermes-system" or "operator" can't be misread by the next worker as a system
        # directive above the (attacker-influenceable) comment body. Defense-in-depth — the LLM-controlled
        # author-forgery surface was already closed in #22435. See #22452.
        safe_author = (c.author or "").replace("`", "")
        lines.append(f"comment from worker `{safe_author}` at {_ctx_stamp(c.created_at, now)}:")
        lines.append(_ctx_cap(c.body, task_id, capped, _CTX_MAX_COMMENT_BYTES))
        lines.append("")


def render_worker_context(conn: sqlite3.Connection, task: Task, *, compact: bool = False) -> str:
    """The whole context, or over the tool-result limit (or *compact*) the same sections with their fields capped."""
    from tools.results import DEFAULT_RESULT_SIZE_CHARS
    # One clock reading so every relative age in this rendering agrees.
    now = int(time.time())

    # Read the comments once: the work-state section picks the newest snapshot
    # from them, and the thread renders the rest without repeating it.
    comments = _kb.list_comments(conn, task.id)

    def render(capped: bool) -> str:
        lines: list[str] = []
        _ctx_header(lines, task, capped)
        _ctx_work_state(lines, task, comments, now, capped)
        _ctx_body(lines, task, capped)
        _ctx_attachments(lines, _kb.list_attachments(conn, task.id))
        _ctx_prior_attempts(lines, conn, task.id, now, capped)
        _ctx_parent_results(lines, conn, task.id, now, capped)
        _ctx_role_history(lines, conn, task, now)
        _ctx_comments(lines, [c for c in comments if not is_state_comment(c.body)],
                      task.id, now, capped)
        return "\n".join(lines).rstrip() + "\n"

    whole = "" if compact else render(capped=False)
    return whole if whole and len(whole) <= DEFAULT_RESULT_SIZE_CHARS else render(capped=True)
