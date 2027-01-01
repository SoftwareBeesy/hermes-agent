"""``death_cause`` derivation: precedence, the seven labels, and persistence."""

from __future__ import annotations

import sqlite3

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli.kanban_death_cause import (
    DEATH_CAUSE_ADMISSION_FAILURE,
    DEATH_CAUSE_ENGINE_RESTART,
    DEATH_CAUSE_HOST_REBOOT,
    DEATH_CAUSE_ITERATION_CEILING,
    DEATH_CAUSE_NO_VERDICT,
    DEATH_CAUSE_OTHER,
    DEATH_CAUSE_WORKER_LOST,
    DEATH_CAUSES,
    NON_DEATH_OUTCOMES,
    derive_death_cause,
    is_death_outcome,
)


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    kb.init_db()
    return home


def _cause(**overrides):
    kwargs = {"outcome": "crashed", **overrides}
    return derive_death_cause(**kwargs)


def test_host_reboot_within_ten_minutes_of_boot():
    assert _cause(started_at=1000, died_at=2240, boot_time=2000) == DEATH_CAUSE_HOST_REBOOT


def test_host_reboot_not_claimed_forty_minutes_after_boot():
    """No heartbeat: the reclaim instant stays the only fallback anchor."""
    assert _cause(started_at=1000, died_at=4400, boot_time=2000, error="boom") == DEATH_CAUSE_OTHER


def test_host_reboot_without_heartbeat_keeps_the_reclaim_window():
    assert _cause(
        started_at=1000, last_alive_at=None, died_at=2240, boot_time=2000,
    ) == DEATH_CAUSE_HOST_REBOOT


def test_host_reboot_uses_last_alive_when_reclaim_arrives_late():
    assert _cause(
        started_at=1000, last_alive_at=1950, died_at=3200, boot_time=2000,
    ) == DEATH_CAUSE_HOST_REBOOT


def test_host_reboot_not_claimed_when_the_worker_died_hours_before_boot():
    assert _cause(
        started_at=1000, last_alive_at=1200, died_at=20300, boot_time=20000,
        error="managed worker lost",
    ) == DEATH_CAUSE_WORKER_LOST


def test_heartbeat_after_boot_is_ignored_and_reclaim_anchors_the_window():
    assert _cause(
        started_at=1000, last_alive_at=2500, died_at=2240, boot_time=2000,
    ) == DEATH_CAUSE_HOST_REBOOT


def test_host_reboot_requires_start_before_boot():
    assert _cause(started_at=2100, died_at=2240, boot_time=2000, error="boom") == DEATH_CAUSE_OTHER


@pytest.mark.parametrize("exit_code", [130, 143])
def test_engine_restart_exit_codes(exit_code):
    assert _cause(exit_code=exit_code, error="anything") == DEATH_CAUSE_ENGINE_RESTART


def test_engine_restart_interrupt_cause_and_owner_note():
    assert _cause(interrupt_cause="engine_shutdown", error="x") == DEATH_CAUSE_ENGINE_RESTART
    assert _cause(
        error="owner admission settled interrupted",
    ) == DEATH_CAUSE_ENGINE_RESTART


def test_engine_restart_beats_no_verdict_on_exit_130():
    assert _cause(exit_code=130, error="protocol violation: without kanban_complete") == (
        DEATH_CAUSE_ENGINE_RESTART
    )


def test_host_reboot_beats_engine_restart():
    assert _cause(
        started_at=1000, died_at=2200, boot_time=2000, exit_code=130,
    ) == DEATH_CAUSE_HOST_REBOOT


@pytest.mark.parametrize(
    "overrides,expected",
    [
        (
            {"started_at": 1000, "died_at": 2200, "boot_time": 2000, "exit_code": 130,
             "error": "protocol violation"},
            DEATH_CAUSE_HOST_REBOOT,
        ),
        (
            {"exit_code": 143, "error": "protocol violation: ended without kanban_complete"},
            DEATH_CAUSE_ENGINE_RESTART,
        ),
        (
            {"exit_code": 0,
             "error": "Iteration budget exhausted (500/500); managed worker lost"},
            DEATH_CAUSE_NO_VERDICT,
        ),
        (
            {"exit_code": 0,
             "error": "owner admission settled failed; managed worker lost"},
            DEATH_CAUSE_NO_VERDICT,
        ),
        (
            {"error": "Iteration budget exhausted; spawn failed; managed worker lost"},
            DEATH_CAUSE_ITERATION_CEILING,
        ),
        (
            {"error": "spawn failed; managed worker lost"},
            DEATH_CAUSE_ADMISSION_FAILURE,
        ),
        (
            {"error": "managed worker lost"},
            DEATH_CAUSE_WORKER_LOST,
        ),
        (
            {"error": "unclassified"},
            DEATH_CAUSE_OTHER,
        ),
    ],
)
def test_precedencia_da_escada_com_sinais_sobrepostos(overrides, expected):
    assert _cause(**overrides) == expected


@pytest.mark.parametrize(
    "overrides",
    [
        {"exit_code": 0},
        {"error": "protocol violation: ended without kanban_complete"},
        {"error": "worker ended without kanban_complete"},
    ],
)
def test_no_verdict(overrides):
    assert _cause(**overrides) == DEATH_CAUSE_NO_VERDICT


def test_iteration_ceiling_from_error_and_timed_out_500():
    assert _cause(error="Iteration budget exhausted (500/500)") == DEATH_CAUSE_ITERATION_CEILING
    assert _cause(outcome="timed_out", error="used 500/500 turns") == DEATH_CAUSE_ITERATION_CEILING


@pytest.mark.parametrize(
    "error",
    ["owner admission settled failed", "spawn_failures=3", "spawn failed: no profile"],
)
def test_admission_failure(error):
    assert _cause(error=error) == DEATH_CAUSE_ADMISSION_FAILURE


@pytest.mark.parametrize(
    "overrides",
    [
        {"error": "managed worker lost"},
        {"error": "managed_worker_failed"},
        {"error": "pid 42 not alive"},
        {"error": "EOFError while reading worker reply"},
        {"exit_code": 137, "error": "managed worker lost"},
    ],
)
def test_worker_lost(overrides):
    assert _cause(**overrides) == DEATH_CAUSE_WORKER_LOST


def test_unknown_death_is_other():
    assert _cause(error="something unusual") == DEATH_CAUSE_OTHER
    assert _cause(error=None) == DEATH_CAUSE_OTHER


@pytest.mark.parametrize("outcome", sorted(NON_DEATH_OUTCOMES))
def test_non_death_outcome_has_no_cause(outcome):
    assert is_death_outcome(outcome) is False
    assert _cause(outcome=outcome, error="managed worker lost", exit_code=137) is None


def test_seven_causes_are_stable_across_twenty_derivations():
    cases = {
        DEATH_CAUSE_HOST_REBOOT: {"started_at": 1000, "died_at": 2100, "boot_time": 2000},
        DEATH_CAUSE_ENGINE_RESTART: {"exit_code": 143},
        DEATH_CAUSE_NO_VERDICT: {"exit_code": 0},
        DEATH_CAUSE_ITERATION_CEILING: {"error": "Iteration budget exhausted"},
        DEATH_CAUSE_ADMISSION_FAILURE: {"error": "owner admission settled failed"},
        DEATH_CAUSE_WORKER_LOST: {"error": "managed worker lost"},
        DEATH_CAUSE_OTHER: {"error": "unclassified"},
    }
    assert set(cases) == set(DEATH_CAUSES)
    assert len(cases) == len(DEATH_CAUSES) == 7
    for expected, overrides in cases.items():
        assert {_cause(**overrides) for _ in range(20)} == {expected}


@pytest.mark.parametrize(
    "outcome",
    ["crashed", "timed_out", "failed", "gave_up", "reclaimed", "spawn_failed",
     "engine_stopped", "rate_limited", "stale", "interrupted", "refused"],
)
def test_no_death_outcome_is_left_null(outcome):
    assert _cause(outcome=outcome, error="unclassified failure") == DEATH_CAUSE_OTHER


OLD_TASK_RUNS_DDL = """
CREATE TABLE task_runs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id             TEXT NOT NULL,
    profile             TEXT,
    step_key            TEXT,
    status              TEXT NOT NULL,
    claim_lock          TEXT,
    claim_expires       INTEGER,
    worker_pid          INTEGER,
    worker_started_at   INTEGER,
    max_runtime_seconds INTEGER,
    last_heartbeat_at   INTEGER,
    started_at          INTEGER NOT NULL,
    ended_at            INTEGER,
    outcome             TEXT,
    summary             TEXT,
    metadata            TEXT,
    error               TEXT
)
"""


def test_existing_board_gains_death_cause_without_rebuilding(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)

    conn = sqlite3.connect(kb.kanban_db_path())
    conn.execute(OLD_TASK_RUNS_DDL)
    conn.execute(
        "INSERT INTO task_runs (id, task_id, status, started_at) VALUES (7, 't1', 'crashed', 1)"
    )
    conn.commit()
    conn.close()

    kb.init_db()

    with kbc.connect() as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(task_runs)")}
        row = conn.execute("SELECT id, death_cause FROM task_runs").fetchone()
    assert "death_cause" in columns
    assert row["id"] == 7
    assert row["death_cause"] is None


def test_twenty_bookings_cover_the_seven_causes(kanban_home, monkeypatch, capsys):
    """Same connection, temporary board: 20 closes, each with ``death_cause`` written."""
    import time

    from hermes_cli import kanban_death_cause as d

    now = int(time.time())
    monkeypatch.setattr(d, "current_boot_time", lambda: now - 240)

    bookings = [
        (DEATH_CAUSE_ENGINE_RESTART, "crashed", "[owner admission settled interrupted]", 130),
        (DEATH_CAUSE_ENGINE_RESTART, "crashed", "[owner admission settled interrupted]", 130),
        (DEATH_CAUSE_ENGINE_RESTART, "crashed", "[owner admission settled interrupted]", 130),
        (DEATH_CAUSE_ENGINE_RESTART, "crashed", "[owner admission settled interrupted]", 130),
        (DEATH_CAUSE_ENGINE_RESTART, "crashed", "[owner admission settled interrupted]", 130),
        (DEATH_CAUSE_ENGINE_RESTART, "crashed", "[owner admission settled interrupted]", 130),
        (DEATH_CAUSE_NO_VERDICT, "crashed", "protocol violation: ended without kanban_complete", None),
        (DEATH_CAUSE_NO_VERDICT, "crashed", "ended without kanban_complete", None),
        (DEATH_CAUSE_NO_VERDICT, "crashed", "model stopped after one more turn", 0),
        (DEATH_CAUSE_WORKER_LOST, "crashed", "managed worker lost", 137),
        (DEATH_CAUSE_WORKER_LOST, "crashed", "managed worker lost: EOFError: cannot read from timed out object", None),
        (DEATH_CAUSE_WORKER_LOST, "crashed", "managed_worker_failed", 1),
        (DEATH_CAUSE_ITERATION_CEILING, "timed_out", "Iteration budget exhausted (500/500)", None),
        (DEATH_CAUSE_ITERATION_CEILING, "timed_out", "used 500/500 turns", None),
        (DEATH_CAUSE_ITERATION_CEILING, "crashed", "Iteration budget exhausted", None),
        (DEATH_CAUSE_ADMISSION_FAILURE, "spawn_failed", "owner admission settled failed", None),
        (DEATH_CAUSE_ADMISSION_FAILURE, "spawn_failed", "spawn_failed: spawn failed", 1),
        (DEATH_CAUSE_HOST_REBOOT, "crashed", "host went away", None),
        (DEATH_CAUSE_HOST_REBOOT, "crashed", "host went away", None),
        (DEATH_CAUSE_OTHER, "failed", "unclassified failure", None),
    ]
    assert len(bookings) == 20
    assert {cause for cause, *_ in bookings} == set(DEATH_CAUSES)

    rows = []
    with kbc.connect() as conn:
        for index, (expected, outcome, error, exit_code) in enumerate(bookings, 1):
            task_id = kb.create_task(conn, title=f"booking {index}", assignee="alice")
            conn.execute("UPDATE tasks SET status = 'ready' WHERE id = ?", (task_id,))
            kb.claim_task(conn, task_id, claimer="host:worker")
            run_id = conn.execute(
                "SELECT current_run_id FROM tasks WHERE id = ?", (task_id,),
            ).fetchone()[0]
            if expected == DEATH_CAUSE_HOST_REBOOT:
                with kb.write_txn(conn):
                    conn.execute(
                        "UPDATE task_runs SET started_at = ? WHERE id = ?", (now - 1000, run_id),
                    )
            with kb.write_txn(conn):
                kb._end_run(
                    conn, task_id, outcome=outcome, error=error,
                    metadata={"exit_code": exit_code} if exit_code is not None else None,
                )
            stored = conn.execute(
                "SELECT death_cause FROM task_runs WHERE id = ?", (run_id,),
            ).fetchone()[0]
            assert stored == expected, (index, outcome, error, stored, expected)
            rows.append((run_id, outcome, error, stored))

    print("run_id,outcome,error,death_cause")
    for row in rows:
        print(f"{row[0]},{row[1]},{row[2]},{row[3]}")
    out = capsys.readouterr().out
    assert out.count("\n") == 21


def test_end_run_persists_cause_and_none_for_completed(kanban_home):
    with kbc.connect() as conn:
        crashed = kb.create_task(conn, title="crashed", assignee="alice")
        kb.claim_task(conn, crashed, claimer="host:worker")
        with kb.write_txn(conn):
            kb._end_run(conn, crashed, outcome="crashed", error="managed worker lost")

        finished = kb.create_task(conn, title="finished", assignee="alice")
        kb.claim_task(conn, finished, claimer="host:worker")
        with kb.write_txn(conn):
            kb._end_run(conn, finished, outcome="completed", summary="done")

        causes = dict(conn.execute(
            "SELECT task_id, death_cause FROM task_runs ORDER BY id",
        ).fetchall())
    assert causes[crashed] == DEATH_CAUSE_WORKER_LOST
    assert causes[finished] is None


def test_end_run_reads_last_heartbeat_at_for_the_reboot_window(kanban_home, monkeypatch):
    """``last_heartbeat_at`` recorded on ``task_runs`` reaches the label."""
    import time

    from hermes_cli import kanban_death_cause as d

    now = int(time.time())
    boot = now - 100
    monkeypatch.setattr(d, "current_boot_time", lambda: boot)

    with kbc.connect() as conn:
        task_id = kb.create_task(conn, title="stale death", assignee="alice")
        kb.claim_task(conn, task_id, claimer="host:worker")
        run_id = conn.execute(
            "SELECT current_run_id FROM tasks WHERE id = ?", (task_id,),
        ).fetchone()[0]
        with kb.write_txn(conn):
            conn.execute(
                "UPDATE task_runs SET started_at = ?, last_heartbeat_at = ? WHERE id = ?",
                (boot - 5000, boot - 3000, run_id),
            )
        with kb.write_txn(conn):
            kb._end_run(conn, task_id, outcome="crashed", error="managed worker lost")
        stored = conn.execute(
            "SELECT death_cause FROM task_runs WHERE id = ?", (run_id,),
        ).fetchone()[0]
    assert stored != DEATH_CAUSE_HOST_REBOOT
    assert stored == DEATH_CAUSE_WORKER_LOST
