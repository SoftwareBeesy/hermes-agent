"""Tests: a worker lost WITH its gateway is infrastructure, not a task failure.

On 2026-12-02 22:41 the host rebooted. Every managed worker died with it, the
dispatcher's crash sweep found sixteen ``pid N not alive`` rows in one tick,
collapsed them into ONE ``_error_fingerprint`` and tripped the systemic rule:
sixteen cards went ``gave_up`` at ``effective_limit: 1`` (``sticky: true``) and
none came back on its own. Nothing about those cards had failed — the machine
did.

``_reclaim_dead_workers`` now asks ``_owner_loss_is_infrastructure`` first: when
the PID that owns the claim lock is gone AND the run either carries a different
machine instantiation (reboot / container recreate) or the gateway left a clean
stop receipt for this boot that is not older than the run, the card goes back to
its retry phase with the run booked ``reclaimed`` and ``consecutive_failures``
untouched. Everything else keeps the old accounting, fail closed.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_dispatch as kbd
from hermes_constants import get_process_hermes_home

OLD_EPOCH = "00000000-0000-0000-0000-000000000000:1"


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_KANBAN_HOME", str(home))
    monkeypatch.setenv("HERMES_KANBAN_CRASH_GRACE_SECONDS", "0")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    db_path = kb.kanban_db_path(board="default")
    kb._INITIALIZED_PATHS.discard(str(db_path.resolve()))
    kb.init_db()
    return home


@pytest.fixture
def conn(kanban_home):
    with kbc.connect() as c:
        yield c


def _dead_pid() -> int:
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


def _running_card(conn, *, claim_owner: int, worker_pid: int, fingerprint: str) -> str:
    host = kb._claimer_id().split(":", 1)[0]
    tid = kb.create_task(conn, title="owner loss", assignee="w")
    kb.claim_task(conn, tid, claimer=f"{host}:{claim_owner}")
    conn.execute(
        "UPDATE tasks SET worker_pid=?, worker_started_at=?, started_at=?, claim_expires=? "
        "WHERE id=?",
        (worker_pid, fingerprint, int(time.time()) - 3600, int(time.time()) + 3600, tid),
    )
    conn.commit()
    return tid


def _state(conn, tid):
    row = conn.execute(
        "SELECT status, consecutive_failures FROM tasks WHERE id=?", (tid,)
    ).fetchone()
    kinds = {
        r["kind"] for r in conn.execute("SELECT kind FROM task_events WHERE task_id=?", (tid,))
    }
    outcomes = {
        r["outcome"] for r in conn.execute("SELECT outcome FROM task_runs WHERE task_id=?", (tid,))
    }
    return row["status"], row["consecutive_failures"], kinds, outcomes


def _write_receipt(*, at: float | None = None, pid: int) -> None:
    from gateway.drain_control import current_instantiation_epoch

    epoch = current_instantiation_epoch()
    (get_process_hermes_home() / kbd.CLEAN_STOP_RECEIPT_FILENAME).write_text(
        json.dumps(
            {
                "at": time.time() if at is None else at,
                "boot_id": epoch.split(":", 1)[0],
                "epoch": epoch,
                "pid": pid,
            }
        ),
        encoding="utf-8",
    )


def test_reboot_orphan_is_reclaimed_without_counting_a_failure(conn):
    """The incident: worker and gateway both died in the reboot."""
    tid = _running_card(
        conn, claim_owner=_dead_pid(), worker_pid=_dead_pid(),
        fingerprint=f"{OLD_EPOCH}|12345.67",
    )

    crashed = kbd.detect_crashed_workers(conn)

    status, failures, kinds, outcomes = _state(conn, tid)
    assert tid in kbd.detect_crashed_workers._last_reclaimed
    assert tid not in crashed
    assert status == "ready"
    assert failures == 0
    assert "reclaimed" in kinds and "gave_up" not in kinds
    assert "reclaimed" in outcomes


def test_same_boot_clean_stop_receipt_reclaims(conn):
    """Planned gateway restart on the same boot: the receipt excuses the worker."""
    from gateway.drain_control import current_instantiation_epoch

    owner = _dead_pid()
    _write_receipt(pid=owner)
    tid = _running_card(
        conn, claim_owner=owner, worker_pid=_dead_pid(),
        fingerprint=f"{current_instantiation_epoch()}|12345.67",
    )

    kbd.detect_crashed_workers(conn)

    status, failures, kinds, _ = _state(conn, tid)
    assert status == "ready"
    assert failures == 0
    assert "reclaimed" in kinds and "gave_up" not in kinds


def test_receipt_written_by_another_process_does_not_excuse_the_run(conn):
    """A receipt identifies the instance, not just the boot: another writer cannot excuse us."""
    from gateway.drain_control import current_instantiation_epoch

    owner = _dead_pid()
    other = _dead_pid()
    while other == owner:
        other = _dead_pid()
    _write_receipt(pid=other)
    tid = _running_card(
        conn, claim_owner=owner, worker_pid=_dead_pid(),
        fingerprint=f"{current_instantiation_epoch()}|12345.67",
    )
    row = conn.execute(
        "SELECT claim_lock, worker_started_at, started_at FROM tasks WHERE id=?", (tid,)
    ).fetchone()
    lock = row["claim_lock"]
    fingerprint = row["worker_started_at"]
    started_at = kb._to_epoch(row["started_at"])

    assert kbd._owner_loss_is_infrastructure(lock, fingerprint, started_at) is False

    kbd.detect_crashed_workers(conn)

    _, failures, kinds, _ = _state(conn, tid)
    assert "reclaimed" not in kinds
    assert "crashed" in kinds
    assert failures == 1


def test_receipt_with_non_int_pid_is_ignored(conn):
    """Fail closed on a malformed receipt: a string pid is not a process identity."""
    from gateway.drain_control import current_instantiation_epoch

    epoch = current_instantiation_epoch()
    (get_process_hermes_home() / kbd.CLEAN_STOP_RECEIPT_FILENAME).write_text(
        json.dumps(
            {
                "at": time.time(),
                "boot_id": epoch.split(":", 1)[0],
                "epoch": epoch,
                "pid": "1234",
            }
        ),
        encoding="utf-8",
    )
    tid = _running_card(
        conn, claim_owner=_dead_pid(), worker_pid=_dead_pid(),
        fingerprint=f"{current_instantiation_epoch()}|12345.67",
    )

    kbd.detect_crashed_workers(conn)

    _, failures, kinds, _ = _state(conn, tid)
    assert "reclaimed" not in kinds
    assert failures == 1


def test_same_boot_without_receipt_still_charges_the_card(conn):
    """Fail closed: an unclean gateway death on the same boot keeps the old accounting."""
    from gateway.drain_control import current_instantiation_epoch

    tid = _running_card(
        conn, claim_owner=_dead_pid(), worker_pid=_dead_pid(),
        fingerprint=f"{current_instantiation_epoch()}|12345.67",
    )

    kbd.detect_crashed_workers(conn)

    status, failures, kinds, outcomes = _state(conn, tid)
    assert "reclaimed" not in kinds
    assert "crashed" in kinds and "crashed" in outcomes
    assert failures == 1
    assert status == "ready"  # one failure charged; the card keeps its retry (limit 2)


def test_stale_receipt_from_an_earlier_stop_does_not_excuse_a_later_run(conn):
    """A receipt older than the run cannot excuse it."""
    from gateway.drain_control import current_instantiation_epoch

    owner = _dead_pid()
    _write_receipt(at=time.time() - 7200, pid=owner)
    tid = _running_card(
        conn, claim_owner=owner, worker_pid=_dead_pid(),
        fingerprint=f"{current_instantiation_epoch()}|12345.67",
    )

    kbd.detect_crashed_workers(conn)

    _, failures, kinds, _ = _state(conn, tid)
    assert "reclaimed" not in kinds
    assert failures == 1


def test_live_claim_owner_keeps_crash_accounting(conn):
    """A worker whose claim owner is still alive (us) is a genuine crash."""
    import os

    tid = _running_card(
        conn, claim_owner=os.getpid(), worker_pid=_dead_pid(),
        fingerprint=f"{OLD_EPOCH}|12345.67",
    )

    kbd.detect_crashed_workers(conn)

    _, failures, kinds, _ = _state(conn, tid)
    assert "reclaimed" not in kinds
    assert "crashed" in kinds
    assert failures == 1
