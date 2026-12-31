"""Owner-absent host faults are booked apart from the work budget (KANADMISSION1).

The incident this pins: a managed worker lost the ``worker.adopt`` handshake under an owner
(the profile gateway) that then died with its admission settled ``interrupted``. The card sat
``running`` with an elapsed claim; the dispatcher's reclaim charged ``consecutive_failures`` and
eventually blocked it as if the card had spent its retries. These tests pin the split:

  1. claiming a burst of owner-absent lapsed cards books ``infra_failures`` and leaves
     ``consecutive_failures`` at 0 — no ``gave_up`` (host faults never emit it);
  2. a genuine work crash (no owner receipt, worker pid dead) still charges the work budget;
  3. the infra ceiling survives ``unblock_task``: the operator's nudge resets neither
     ``infra_failures`` nor the untouched ``consecutive_failures``;
  4. a new owner takes possession of a claim whose previous owner is provably gone, and is
     refused only while that owner is genuinely alive.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import psutil
import pytest

from gateway.session_kanban import _admit_claim
from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_dispatch as kbd
from hermes_cli.process_identity import worker_birth
from persistence.core.errors import AuthorityRefusal
from persistence_assembly import open_persistence, profile_scope
from tests.fixtures.storage_seed import seed_admission, seed_session

NOW = int(time.time())
HOST = kb._claimer_id().split(":", 1)[0]
FINGERPRINT = "6a232414-2dbf-40ab-a534-d9b71db05658:116|4162240"
CLAIM_LAPSED = -1800


def _absent_pid(base: int = 3_800_000) -> int:
    pid = base
    while psutil.pid_exists(pid):
        pid += 1
    return pid


@pytest.fixture
def board(tmp_path, monkeypatch):
    """An isolated HERMES_HOME board plus the owner ledger a receipt points at."""
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_KANBAN_CRASH_GRACE_SECONDS", "0")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    conn = kbc.connect()
    ledger = tmp_path / "state.db"
    with open_persistence(profile_scope(home=tmp_path), eager=True) as store:
        seed_session(store, "sess-1", "cli")
        yield _Board(conn, ledger, store)
    conn.close()


class _Board:
    def __init__(self, conn, ledger: Path, store):
        self.conn = conn
        self.ledger = ledger
        self.store = store

    def running(
        self, tid: str = "t_lost", *, record_worker_pid: bool = True, owner: bool = True,
        admission=("terminal", "interrupted"), claim_expires_in: int = 900,
        heartbeat_age=None, dead_seconds: int = 120, owner_pid=None,
    ) -> int:
        worker_pid = _absent_pid()
        lock = f"{HOST}:{_absent_pid(base=3_900_000)}"
        started = NOW - dead_seconds
        run_id = int(self.conn.execute(
            "INSERT INTO task_runs (task_id, profile, status, claim_lock, claim_expires, "
            "worker_pid, started_at) VALUES (?, 'fan', 'running', ?, ?, ?, ?)",
            (tid, lock, NOW + claim_expires_in, worker_pid if record_worker_pid else None, started),
        ).lastrowid)
        self.conn.execute(
            "INSERT INTO tasks (id, title, assignee, status, created_at, claim_lock, claim_expires, "
            "worker_pid, worker_started_at, last_heartbeat_at, current_run_id, started_at, priority) "
            "VALUES (?, ?, 'fan', 'running', ?, ?, ?, ?, ?, ?, ?, ?, 5)",
            (tid, tid, NOW - 86400, lock, NOW + claim_expires_in,
             worker_pid if record_worker_pid else None,
             FINGERPRINT if record_worker_pid else None,
             (NOW - heartbeat_age) if heartbeat_age is not None else None, run_id, started),
        )
        self.event(tid, run_id, "claimed", {"lock": lock, "expires": NOW + claim_expires_in}, started)
        self.event(tid, run_id, "spawned",
                   {"pid": worker_pid, "started_at": FINGERPRINT} if record_worker_pid else {}, started)
        if owner:
            request_id = f'kanban:["default","{tid}",{run_id}]'
            self.event(tid, run_id, "owner_admitted",
                       {"db": str(self.ledger), "session_id": "sess-1",
                        "pid": owner_pid or _absent_pid(base=3_950_000),
                        "request_id": request_id}, started + 3)
            if admission:
                seed_admission(self.store, "sess-1", request_id, *admission)
        self.conn.commit()
        return run_id

    def event(self, tid: str, run: int, kind: str, payload: dict, ts: int) -> None:
        self.conn.execute(
            "INSERT INTO task_events (task_id, run_id, kind, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?)", (tid, run, kind, json.dumps(payload), ts))

    def state(self, tid: str) -> dict:
        return dict(self.conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone())

    def run(self, run_id: int) -> dict:
        return dict(self.conn.execute("SELECT * FROM task_runs WHERE id = ?", (run_id,)).fetchone())

    def kinds(self, tid: str, run_id=None) -> list[str]:
        if run_id is None:
            rows = self.conn.execute(
                "SELECT kind FROM task_events WHERE task_id = ? ORDER BY id", (tid,))
        else:
            rows = self.conn.execute(
                "SELECT kind FROM task_events WHERE task_id = ? AND run_id = ? ORDER BY id",
                (tid, run_id))
        return [r[0] for r in rows]

    def tick(self, *, failure_limit: int | None = None) -> kbd.DispatchResult:
        return kbd.dispatch_once(self.conn, max_spawn=0, failure_limit=failure_limit,
                                 stale_timeout_seconds=0)


def test_a_burst_of_owner_absent_claims_books_only_infra(board):
    """Lapsed claims behind a dead, settled owner are host faults on every card in one tick."""
    runs = {tid: board.running(tid, record_worker_pid=False, claim_expires_in=CLAIM_LAPSED)
            for tid in ("t_burst1", "t_burst2", "t_burst3")}
    board.tick(failure_limit=2)
    for tid, run_id in runs.items():
        row, run = board.state(tid), board.run(run_id)
        assert row["status"] == "ready"
        assert row["consecutive_failures"] == 0            # work budget untouched
        assert row["infra_failures"] == 1
        assert row["last_failure_error"].startswith(kbd.INFRA_ERROR_PREFIX)
        assert run["outcome"] == "reclaimed"
        assert "gave_up" not in board.kinds(tid, run_id)


def test_a_genuine_work_crash_still_charges_the_work_budget(board):
    """No owner receipt + a dead worker pid is a spent attempt, not a host fault."""
    run_id = board.running("t_work", owner=False, claim_expires_in=900, heartbeat_age=30)
    board.tick(failure_limit=5)
    row, run = board.state("t_work"), board.run(run_id)
    assert run["outcome"] == "crashed"
    assert row["consecutive_failures"] == 1
    assert row["infra_failures"] == 0


def test_a_gateway_drop_with_a_bound_worker_books_only_infra(board):
    """A hard gateway drop with a bound worker is a host fault, not a spent attempt."""
    runs = {}
    for index, tid in enumerate(("t_drop1", "t_drop2", "t_drop3")):
        run_id = board.running(tid, admission=("terminal", "interrupted"))
        state = board.state(tid)
        lock = state["claim_lock"]
        board.event(tid, run_id, "worker_bound",
                    {"pid": _absent_pid(base=3_970_000 + index), "started_at": FINGERPRINT,
                     "claim_lock": lock}, NOW - 110)
        board.event(tid, run_id, "worker_result",
                    {"pid": state["worker_pid"], "exit_code": 130, "claim_lock": lock}, NOW - 100)
        runs[tid] = run_id
    board.conn.commit()

    kbd.dispatch_once(board.conn, max_spawn=0, failure_limit=2, stale_timeout_seconds=0)

    for tid, run_id in runs.items():
        row, run = board.state(tid), board.run(run_id)
        assert row["status"] == "ready"
        assert row["consecutive_failures"] == 0
        assert row["infra_failures"] == 1
        assert "gave_up" not in board.kinds(tid)
        assert run["outcome"] == "crashed"


def test_an_old_owner_receipt_never_books_the_new_attempt_as_infra(board):
    """Evidence from a prior run's owner receipt must not excuse the current attempt."""
    tid = "t_old_run"
    run_one = board.running(tid, admission=("terminal", "interrupted"))
    board.conn.execute(
        "UPDATE task_runs SET status = 'crashed', outcome = 'crashed', ended_at = ? WHERE id = ?",
        (NOW - 60, run_one))
    state = board.state(tid)
    run_two = int(board.conn.execute(
        "INSERT INTO task_runs (task_id, profile, status, claim_lock, claim_expires, "
        "worker_pid, started_at) VALUES (?, 'fan', 'running', ?, ?, ?, ?)",
        (tid, state["claim_lock"], NOW + 900, state["worker_pid"], NOW - 120),
    ).lastrowid)
    board.conn.execute("UPDATE tasks SET current_run_id = ? WHERE id = ?", (run_two, tid))
    board.conn.commit()

    kbd.dispatch_once(board.conn, max_spawn=0, failure_limit=5, stale_timeout_seconds=0)

    row, run = board.state(tid), board.run(run_two)
    assert run["outcome"] == "crashed"
    assert row["consecutive_failures"] == 1
    assert row["infra_failures"] == 0


def test_the_infra_ceiling_blocks_transient_and_survives_unblock(board):
    """At the ceiling the card parks ``transient``; the operator's unblock keeps the count."""
    run_id = board.running("t_ceiling", record_worker_pid=False, claim_expires_in=CLAIM_LAPSED)
    # A card that already spent one genuine attempt, then hit host faults.
    board.conn.execute(
        "UPDATE tasks SET infra_failures = ?, consecutive_failures = 1 WHERE id = 't_ceiling'",
        (kbd.INFRA_FAILURE_LIMIT - 1,))
    board.conn.commit()
    board.tick(failure_limit=2)
    row, run = board.state("t_ceiling"), board.run(run_id)
    assert row["status"] == "blocked"
    assert row["block_kind"] == "transient"
    assert row["infra_failures"] == kbd.INFRA_FAILURE_LIMIT
    assert row["consecutive_failures"] == 1                 # host fault: work budget untouched
    assert "gave_up" not in board.kinds("t_ceiling", run_id)
    assert run["outcome"] == "reclaimed"

    assert kb.unblock_task(board.conn, "t_ceiling") is True
    row = board.state("t_ceiling")
    assert row["status"] == "ready"
    assert row["infra_failures"] == kbd.INFRA_FAILURE_LIMIT   # never reset by an unblock
    assert row["consecutive_failures"] == 1                  # host fault: budget still untouched


def test_a_new_owner_takes_possession_from_a_gone_owner(board):
    """A dead prior owner no longer wedges the claim: the successor writes its own marker."""
    run_id = board.running("t_takeover")
    params = {"board": "default", "task_id": "t_takeover", "run_id": run_id,
              "claim_lock": board.state("t_takeover")["claim_lock"]}
    request_id = f'kanban:["default","t_takeover",{run_id}]'
    prior = json.loads(board.conn.execute(
        "SELECT payload FROM task_events WHERE task_id='t_takeover' AND kind='owner_admitted' "
        "ORDER BY id DESC LIMIT 1").fetchone()[0])
    prior["pid"] = _absent_pid(base=3_960_000)  # provably gone
    board.conn.execute(
        "UPDATE task_events SET payload = ? WHERE task_id='t_takeover' AND kind='owner_admitted'",
        (json.dumps(prior),))
    board.conn.commit()

    with kb.write_txn(board.conn):
        _admit_claim(board.conn, params, "sess-new", str(board.ledger), request_id)

    newest = json.loads(board.conn.execute(
        "SELECT payload FROM task_events WHERE task_id='t_takeover' AND kind='owner_admitted' "
        "ORDER BY id DESC LIMIT 1").fetchone()[0])
    assert newest["session_id"] == "sess-new"
    assert newest["took_over_from"] == prior["session_id"]


def test_a_new_owner_is_refused_while_the_previous_owner_is_alive(board):
    """Possession is handed over only on proof of death, never to steal a live attempt."""
    run_id = board.running("t_live", owner_pid=os.getpid())
    params = {"board": "default", "task_id": "t_live", "run_id": run_id,
              "claim_lock": board.state("t_live")["claim_lock"]}
    prior = json.loads(board.conn.execute(
        "SELECT payload FROM task_events WHERE task_id='t_live' AND kind='owner_admitted' "
        "ORDER BY id DESC LIMIT 1").fetchone()[0])
    prior.update(pid=os.getpid(), birth=worker_birth(psutil.Process()))
    board.conn.execute(
        "UPDATE task_events SET payload = ? WHERE task_id='t_live' AND kind='owner_admitted'",
        (json.dumps(prior),))
    board.conn.commit()

    with pytest.raises(AuthorityRefusal):
        with kb.write_txn(board.conn):
            _admit_claim(board.conn, params, "sess-intruder", str(board.ledger),
                         f'kanban:["default","t_live",{run_id}]')
