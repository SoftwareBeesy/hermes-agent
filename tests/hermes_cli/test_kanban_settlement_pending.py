"""A Kanban run whose settlement is still ``unknown`` must not be booked as a crash.

The owner retains an attempt it could not settle while ``state.db`` is stalled. The worker
waits a bounded time for the receipt to turn terminal and, if it never does, leaves with a
neutral exit code; the dispatcher requeues the card to its source phase without touching
``consecutive_failures``. Only a long enough streak of pending runs is booked ``crashed``, so
a card cannot cycle through the same stall forever.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import time

import pytest

from hermes_cli import gateway_client, kanban_worker_client
from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_dispatch as kbd
from hermes_cli.quiet_single_query import KANBAN_WORKER_EXIT_TRAILER


def _owner(responder, calls):
    """A scripted gateway owner: ``responder(method)`` returns the receipt for one RPC."""

    @asynccontextmanager
    async def connect():
        class _Client:
            def __init__(self):
                self.events = asyncio.Queue()

            async def rpc(self, method, **params):
                calls.append(method)
                receipt = responder(method)
                if method == "kanban.run":
                    return {"session_id": "s1", "receipt": receipt}
                return receipt

        yield _Client()

    return connect


async def _no_sleep(_seconds):
    return None


def _patch_worker(monkeypatch, responder, calls):
    monkeypatch.setattr(gateway_client, "connect_gateway", _owner(responder, calls))
    monkeypatch.setattr(kanban_worker_client.asyncio, "sleep", _no_sleep)
    monkeypatch.delenv("HERMES_TUI_GATEWAY_URL", raising=False)


@pytest.mark.asyncio
async def test_unknown_receipt_waits_then_settles(monkeypatch, tmp_path):
    """``unknown`` is a stall, not a verdict: keep reading until the receipt is terminal."""
    calls: list[str] = []
    statuses = iter(["unknown", "unknown", "terminal"])
    _patch_worker(
        monkeypatch,
        lambda _method: {"status": next(statuses), "admission_id": "a1"},
        calls,
    )
    monkeypatch.setenv("HERMES_KANBAN_SETTLEMENT_WAIT_S", "5")
    from gateway import session_kanban
    monkeypatch.setattr(session_kanban, "worker_result", lambda *_: {"exit_code": 0, "last_output": "card closed"})

    rc = await kanban_worker_client.run({"task_id": "t1"}, str(tmp_path / "kanban.db"))

    assert rc == 0
    assert calls == ["kanban.run", "prompt.receipt", "prompt.receipt"]


@pytest.mark.asyncio
async def test_unknown_receipt_gives_up_with_neutral_exit(monkeypatch, tmp_path, capsys):
    """Budget 0 = a single read: hand the decision back with the neutral code, not a refusal."""
    calls: list[str] = []
    _patch_worker(
        monkeypatch,
        lambda _method: {"status": "unknown", "admission_id": "a1"},
        calls,
    )
    monkeypatch.setenv("HERMES_KANBAN_SETTLEMENT_WAIT_S", "0")

    rc = await kanban_worker_client.run({"task_id": "t1"}, str(tmp_path / "kanban.db"))

    err = capsys.readouterr().err
    assert rc == kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE
    assert calls == ["kanban.run"]
    assert "settlement pending" in err
    assert "Kanban owner refused" not in err


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_KANBAN_CRASH_GRACE_SECONDS", "0")
    monkeypatch.setattr(kb, "_pid_alive", lambda _pid: False)
    kbd._recent_worker_exits.clear()
    kb.init_db()
    return home


def _dead_worker_with_log(conn, tid: str, pid: int, rc: int) -> None:
    """Claim ``tid`` for a worker that already exited ``rc`` and wrote its log — never reaped here."""
    host = kb._claimer_id().split(":", 1)[0]
    kb.claim_task(conn, tid, claimer=f"{host}:w{pid}")
    conn.execute(
        "UPDATE tasks SET worker_pid=?, worker_started_at=NULL, started_at=? WHERE id=?",
        (pid, int(time.time()) - 120, tid),
    )
    conn.commit()
    log = kb.worker_log_path(tid)
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"the model said something\n\n{KANBAN_WORKER_EXIT_TRAILER}{rc}\n")


def test_settlement_pending_exit_is_not_a_crash(kanban_home):
    """Trailer 74: a requeue to the source phase, zero failures, the decoded code kept."""
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="t", assignee="a")
        _dead_worker_with_log(conn, tid, 70001, kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE)

        crashed = kbd.detect_crashed_workers(conn)

        ev = conn.execute(
            "SELECT kind FROM task_events WHERE task_id=? ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
        run = conn.execute(
            "SELECT outcome, metadata FROM task_runs WHERE task_id=? ORDER BY id DESC LIMIT 1",
            (tid,)).fetchone()
        task = kb.get_task(conn, tid)
        assert crashed == []
        assert getattr(kbd.detect_crashed_workers, "_last_settlement_pending", []) == [tid]
        assert ev["kind"] == "settlement_pending"
        assert run["outcome"] == "settlement_pending"
        assert task.status == "ready"
        assert task.consecutive_failures == 0
        assert kb._json_dict(run["metadata"]).get("exit_code") == kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE


def test_live_run_in_flight_is_not_convicted(kanban_home, monkeypatch):
    """A live worker beside a dead pending one: the live claim is untouched, the dead one requeues."""
    live_pid, dead_pid = 73001, 73002
    with kbc.connect() as conn:
        live_tid = kb.create_task(conn, title="live", assignee="a")
        dead_tid = kb.create_task(conn, title="pending", assignee="a")
        _dead_worker_with_log(conn, live_tid, live_pid, kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE)
        _dead_worker_with_log(conn, dead_tid, dead_pid, kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE)
        monkeypatch.setattr(kb, "_pid_alive", lambda pid: pid == live_pid)

        crashed = kbd.detect_crashed_workers(conn)

        live = kb.get_task(conn, live_tid)
        pending = kb.get_task(conn, dead_tid)
        assert crashed == []
        assert getattr(kbd.detect_crashed_workers, "_last_settlement_pending", []) == [dead_tid]
        assert live.status == "running"
        assert live.worker_pid == live_pid
        assert pending.status == "ready"
        assert pending.consecutive_failures == 0


def test_settlement_pending_streak_breaks_after_limit(kanban_home):
    """After the exported limit of pending runs the next one is booked ``crashed``, not requeued."""
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="loop", assignee="a")
        for i in range(kbd._SETTLEMENT_PENDING_FAILURE_LIMIT):
            _dead_worker_with_log(conn, tid, 72000 + i, kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE)
            kbd.detect_crashed_workers(conn)
            task = kb.get_task(conn, tid)
            assert task.status == "ready"
            assert task.consecutive_failures == 0

        _dead_worker_with_log(conn, tid, 72100, kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE)
        crashed = kbd.detect_crashed_workers(conn)

        task = kb.get_task(conn, tid)
        run = conn.execute(
            "SELECT outcome FROM task_runs WHERE task_id=? ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
        assert crashed == [tid]
        assert task.consecutive_failures == 1
        assert run["outcome"] == "crashed"
