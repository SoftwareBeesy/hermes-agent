"""Dispatch pause (``hermes kanban drain``): stop raising new workers, nothing else.

The state lives in ``dispatch-pause.json`` next to the board's ``kanban.db`` so a
gateway restart still sees it. Live runs are read-only: the pause never kills,
blocks, or rewrites a card.

``paused_at`` has whole-second resolution, and the recorded event is deduped by
that value: a pause, a resume and a second pause landing inside the same second
collapse into a single ``dispatch_paused`` event, so the board shows the first
pause of that second and misses the later one. Nothing else is lost — the pause
file is rewritten and the resume is unconditional — and widening the field would
change the payload of every recorded event, so the collision stays documented
rather than fixed.
"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import time
from pathlib import Path
from typing import Optional

from hermes_cli import kanban_db as _kb

DISPATCH_PAUSE_FILENAME = "dispatch-pause.json"
DISPATCH_PAUSED_EVENT_TASK_ID = "__dispatch__"
RESUME_COMMAND = "hermes kanban drain --resume"


def dispatch_pause_path(board: Optional[str] = None) -> Path:
    """``dispatch-pause.json`` beside the board DB (same board resolution as the DB)."""
    return _kb.kanban_db_path(board=board).with_name(DISPATCH_PAUSE_FILENAME)


def read_pause_state(board: Optional[str] = None) -> Optional[dict]:
    """The persisted pause state, or ``None`` when dispatch is not paused."""
    try:
        raw = dispatch_pause_path(board).read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        state = json.loads(raw)
    except ValueError:
        return None
    return state if isinstance(state, dict) else None


def pause_dispatch(
    board: Optional[str] = None, *, by: str, reason: Optional[str] = None,
) -> dict:
    """Persist the pause; a second call keeps the first pause's timestamp (idempotent)."""
    existing = read_pause_state(board)
    if existing is not None:
        return existing
    state = {
        "paused_at": int(time.time()),
        "by": by,
        "reason": reason or "",
        "host": socket.gethostname(),
        "pid": os.getpid(),
    }
    path = dispatch_pause_path(board)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return state


def resume_dispatch(board: Optional[str] = None) -> bool:
    """Remove the pause file; ``False`` when dispatch was not paused (never an error)."""
    try:
        dispatch_pause_path(board).unlink()
    except FileNotFoundError:
        return False
    return True


def paused_message(state: dict) -> str:
    return (
        f"dispatch pausado desde {_clock(state.get('paused_at'))} por {state.get('by') or '?'}"
        f" — {RESUME_COMMAND} para voltar"
    )


def record_dispatch_paused(conn: sqlite3.Connection, state: dict) -> bool:
    """One event per pause transition; the tick calls it every time and the dedupe is by ``paused_at``.

    Two pauses inside the same second share the value and the second one is not
    recorded; the module docstring states why that stays as it is.

    One board-scoped ``dispatch_paused`` event for this tick (never one per card),
    skipped when the last recorded pause carries the same ``paused_at``. Returns
    ``True`` when it wrote, ``False`` when the transition was already recorded.
    """
    last = conn.execute(
        "SELECT payload FROM task_events WHERE task_id = ? AND kind = 'dispatch_paused' "
        "ORDER BY id DESC LIMIT 1",
        (DISPATCH_PAUSED_EVENT_TASK_ID,),
    ).fetchone()
    if last is not None:
        try:
            previous = json.loads(last["payload"] or "{}")
        except (TypeError, ValueError):
            previous = {}
        if isinstance(previous, dict) and previous.get("paused_at") == state.get("paused_at"):
            return False
    payload = dict(state)
    payload["message"] = paused_message(state)
    with _kb.write_txn(conn):
        _kb._append_event(conn, DISPATCH_PAUSED_EVENT_TASK_ID, "dispatch_paused", payload)
    return True


def list_live_runs(conn: sqlite3.Connection, now: Optional[int] = None) -> list[dict]:
    """``running`` cards whose worker is alive, oldest first, with a relative age."""
    from hermes_cli.kanban_db_dispatch import _worker_alive

    if now is None:
        now = int(time.time())
    rows = conn.execute(
        "SELECT t.id, t.title, t.assignee, t.worker_pid, t.worker_started_at, t.claim_lock,"
        "       r.id AS run_id, r.profile, r.started_at"
        "  FROM tasks t JOIN task_runs r ON r.id = t.current_run_id"
        " WHERE t.status = 'running' AND t.current_run_id IS NOT NULL"
        " ORDER BY r.started_at ASC, r.id ASC"
    ).fetchall()
    live: list[dict] = []
    for row in rows:
        pid = row["worker_pid"]
        if pid is None or not _worker_alive(int(pid), row["worker_started_at"]):
            continue
        started_at = _epoch(row["started_at"]) or now
        age_seconds = max(0, now - started_at)
        live.append({
            "task_id": row["id"],
            "title": row["title"],
            "profile": row["profile"] or row["assignee"],
            "host": (row["claim_lock"] or "").split(":", 1)[0] or None,
            "pid": int(pid),
            "run_id": row["run_id"],
            "started_at": started_at,
            "age_seconds": age_seconds,
            "age": format_age(age_seconds),
        })
    return live


def format_age(seconds: int) -> str:
    """``X h YY min`` (or ``YY min`` under an hour) — the age an operator reads before a restart."""
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes = remainder // 60
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"


def dying_on_restart_line(count: int) -> str:
    return (
        f"{count} trabalhos em curso morrem se você reiniciar agora; "
        "a pausa impede novos, não salva estes"
    )


def _epoch(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _clock(ts) -> str:
    epoch = _epoch(ts)
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch)) if epoch else "?"
