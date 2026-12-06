"""Settlement-pending: a worker whose owner retained its result after a storage stall exits
NEUTRAL (74), not rc=1.

The owner's ``prompt.receipt`` can stay ``unknown`` when its board write hits a storage stall
(``database is locked`` / ``WriterMutexTimeout``). The attempt did not fail — the owner retained
it — so the worker must keep insisting for a bounded wait and then leave with a neutral sentinel
exit. The dispatcher requeues the card WITHOUT charging ``consecutive_failures`` (or tripping the
breaker), and only a permanent stall (a long streak) is condemned like a crash.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_dispatch as kbd
from hermes_cli import kanban_worker_client as kwc
from hermes_cli.quiet_single_query import KANBAN_WORKER_EXIT_TRAILER


@pytest.fixture
def kanban_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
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


class _FakeClient:
    """Replays ``kanban.run`` then a scripted ``prompt.receipt`` sequence, recording each RPC."""

    def __init__(self, receipts):
        self._receipts = list(receipts)
        self.calls: list[str] = []

    async def rpc(self, method, **kwargs):
        self.calls.append(method)
        if method == "kanban.run":
            return {"session_id": "s1", "receipt": {"admission_id": "a1", "status": "unknown"}}
        return {"status": self._receipts.pop(0)}


_PARAMS = {"board": "default", "task_id": "t", "run_id": 1, "claim_lock": "c"}


def test_worker_insists_on_unknown_until_receipt_terminal(monkeypatch):
    """An ``unknown`` receipt is not final: keep re-reading (it is a read) until it settles."""
    monkeypatch.setattr(kwc, "settlement_wait_budget", lambda: 10.0)

    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr(kwc.asyncio, "sleep", _no_sleep)
    client = _FakeClient(["unknown", "terminal"])
    claim = kwc._Claim(answered=0.0)

    receipt = asyncio.run(kwc._await_receipt(client, _PARAMS, "/tmp/board.db", claim))

    assert receipt["status"] == "terminal"
    assert client.calls == ["kanban.run", "prompt.receipt", "prompt.receipt"]


@pytest.mark.parametrize("raw", ["abc", "", "-5"])
def test_settlement_wait_invalid_or_negative_falls_back_to_default(monkeypatch, raw):
    """An unparseable, empty or negative value never shrinks the wait: it falls back to 30 s."""
    monkeypatch.setenv("HERMES_KANBAN_SETTLEMENT_WAIT_S", raw)
    assert kwc.settlement_wait_budget() == kwc.SETTLEMENT_WAIT_S == 30.0


def test_settlement_wait_accepts_fractional_override(monkeypatch):
    monkeypatch.setenv("HERMES_KANBAN_SETTLEMENT_WAIT_S", "2.5")
    assert kwc.settlement_wait_budget() == 2.5


def test_settlement_wait_zero_reads_once_then_gives_up(monkeypatch):
    """``HERMES_KANBAN_SETTLEMENT_WAIT_S=0`` means a single read: no extra poll, straight out."""
    monkeypatch.setenv("HERMES_KANBAN_SETTLEMENT_WAIT_S", "0")
    client = _FakeClient(["terminal"])
    claim = kwc._Claim(answered=0.0)

    receipt = asyncio.run(kwc._await_receipt(client, _PARAMS, "/tmp/board.db", claim))

    assert receipt["status"] == "unknown"
    assert client.calls == ["kanban.run"]


def test_unknown_receipt_exits_neutral_74(monkeypatch, capsys):
    """An ``unknown`` receipt never raises; it exits with the neutral settlement-pending code."""
    monkeypatch.setenv("HERMES_KANBAN_SETTLEMENT_WAIT_S", "0")
    client = _FakeClient(["terminal"])
    claim = kwc._Claim(answered=0.0)
    receipt = asyncio.run(kwc._await_receipt(client, _PARAMS, "/tmp/board.db", claim))

    rc = kwc._exit_code(receipt, _PARAMS, "/tmp/board.db")

    assert rc == kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE == 74
    assert "settlement pending" in capsys.readouterr().err.lower()


def test_settlement_pending_trailer_requeues_without_failure(kanban_home):
    """74 is booked ``settlement_pending``: ready, zero failures, no crash accounting."""
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="t", assignee="a")
        _dead_worker_with_log(conn, tid, 72001, kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE)

        kbd.detect_crashed_workers(conn)

        ev = conn.execute(
            "SELECT kind FROM task_events WHERE task_id=? ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
        run = conn.execute(
            "SELECT outcome, error, metadata FROM task_runs WHERE task_id=? ORDER BY id DESC LIMIT 1",
            (tid,)).fetchone()
        task = kb.get_task(conn, tid)
        assert ev["kind"] == "settlement_pending"
        assert run["outcome"] == "settlement_pending"
        assert "not alive" not in (run["error"] or "")
        assert kb._json_dict(run["metadata"]).get("exit_code") == kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE
        assert task.status == "ready"
        assert task.consecutive_failures == 0
        assert kbd.detect_crashed_workers._last_auto_blocked == []
        assert kbd.detect_crashed_workers._last_settlement_pending == [tid]
        assert kbd.detect_crashed_workers._last_rate_limited == []


def test_settlement_pending_survives_worker_lost_note(kanban_home):
    """``apply_attempt_note`` only demotes ``protocol_violation``; a settlement-pending booking
    with a ``worker_lost`` marker on the same run stays neutral (it is the host's stall, and the
    owner recording the lost worker does not turn it into a charged crash)."""
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="t", assignee="a")
        _dead_worker_with_log(conn, tid, 72002, kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE)
        run_id = kb.get_task(conn, tid).current_run_id
        kb._append_event(conn, tid, "worker_lost", {"reason": "owner restart"}, run_id=run_id)
        conn.commit()

        kbd.detect_crashed_workers(conn)

        run = conn.execute(
            "SELECT outcome, error, metadata FROM task_runs WHERE task_id=? ORDER BY id DESC LIMIT 1",
            (tid,)).fetchone()
        assert run["outcome"] == "settlement_pending"
        assert kb._json_dict(run["metadata"]).get("worker_lost", {}).get("reason") == "owner restart"
        assert "managed worker lost" in (run["error"] or "")
        assert kb.get_task(conn, tid).status == "ready"
        assert kb.get_task(conn, tid).consecutive_failures == 0


def test_settlement_pending_same_tick_never_trips(kanban_home):
    """Several settlement-pending deaths in one reclaim tick are all neutral — the systemic-crash
    heuristic does not see them (they never enter ``crash_details``)."""
    with kbc.connect() as conn:
        tids = [kb.create_task(conn, title=t, assignee="a") for t in ("a1", "a2", "a3")]
        for i, tid in enumerate(tids):
            _dead_worker_with_log(conn, tid, 73000 + i, kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE)

        kbd.detect_crashed_workers(conn)

        assert detect_auto_blocked() == []
        for tid in tids:
            assert kb.get_task(conn, tid).status == "ready"
            assert kb.get_task(conn, tid).consecutive_failures == 0
            gave_up = conn.execute(
                "SELECT 1 FROM task_events WHERE task_id=? AND kind='gave_up'", (tid,)).fetchone()
            assert gave_up is None


def test_settlement_pending_streak_eventually_gives_up(kanban_home):
    """A PERMANENT stall must not respawn in silence forever: the run after the limit is
    condemned with ``gave_up_reason="settlement_pending_streak"``."""
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="stuck", assignee="a")
        for i in range(kbd._SETTLEMENT_PENDING_FAILURE_LIMIT):
            _dead_worker_with_log(conn, tid, 74000 + i, kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE)
            kbd.detect_crashed_workers(conn)
            assert kb.get_task(conn, tid).status == "ready"

        _dead_worker_with_log(
            conn, tid, 74000 + kbd._SETTLEMENT_PENDING_FAILURE_LIMIT, kb.KANBAN_SETTLEMENT_PENDING_EXIT_CODE)
        kbd.detect_crashed_workers(conn)

        task = kb.get_task(conn, tid)
        assert task.status == "blocked"
        assert detect_auto_blocked() == [tid]
        gave_up = conn.execute(
            "SELECT payload FROM task_events WHERE task_id=? AND kind='gave_up' ORDER BY id DESC LIMIT 1",
            (tid,)).fetchone()
        payload = kb._json_dict(gave_up["payload"])
        assert payload["gave_up_reason"] == "settlement_pending_streak"
        assert payload["trigger_outcome"] == "crashed"


def detect_auto_blocked():
    return list(getattr(kbd.detect_crashed_workers, "_last_auto_blocked", []))


def test_settlement_pending_guard_cools_down_then_respawns(kanban_home, monkeypatch):
    """Within the cooldown the guard defers with ``settlement_pending_cooldown``; after it, it
    allows a probe — and crucially does NOT fall into ``blocker_auth`` even when the retained
    run's text happens to look like auth, because the stall is the host's, not the card's."""
    import hermes_cli.kanban_db as _kb

    monkeypatch.setenv("HERMES_KANBAN_RATE_LIMIT_COOLDOWN_SECONDS", "0")
    monkeypatch.setenv("HERMES_KANBAN_SETTLEMENT_PENDING_COOLDOWN_SECONDS", "60")
    now = 5_000_000

    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="sp-guard", assignee="a")
        kb.claim_task(conn, tid)
        run_id = kb.get_task(conn, tid).current_run_id
        auth_text = "pid 1 exited settlement-pending (exit 74): 401 Unauthorized — requeued"
        conn.execute(
            "UPDATE task_runs SET outcome='settlement_pending', status='settlement_pending', "
            "ended_at=?, error=? WHERE id=?",
            (now, auth_text, run_id),
        )
        conn.execute(
            "UPDATE tasks SET status='ready', current_run_id=NULL, claim_lock=NULL, "
            "claim_expires=NULL, worker_pid=NULL, last_failure_error=? WHERE id=?",
            (auth_text, tid),
        )
        conn.commit()

        monkeypatch.setattr(_kb.time, "time", lambda: now + 30)
        assert kbd.check_respawn_guard(conn, tid) == "settlement_pending_cooldown"

        # Past the cooldown: allowed (None), NOT trapped by blocker_auth despite the auth text.
        monkeypatch.setattr(_kb.time, "time", lambda: now + 120)
        assert kbd.check_respawn_guard(conn, tid) is None
