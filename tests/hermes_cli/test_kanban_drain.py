"""``hermes kanban drain``: pause new spawns, never touch a live run."""

from __future__ import annotations

import argparse
import json
import os
import time

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_dispatch as kbd
from hermes_cli import kanban_drain as kdr


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    kb.init_db()
    return home


def _ready_task(conn, title):
    task_id = kb.create_task(conn, title=title, assignee="alice")
    conn.execute("UPDATE tasks SET status = 'ready' WHERE id = ?", (task_id,))
    return task_id


def _dispatch_events(conn):
    return conn.execute(
        "SELECT task_id, payload FROM task_events WHERE kind = 'dispatch_paused' ORDER BY id",
    ).fetchall()


def test_paused_tick_spawns_nothing_and_records_one_event(
    kanban_home, all_assignees_spawnable,
):
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    kdr.pause_dispatch(by="tester", reason="maintenance")
    with kbc.connect() as conn:
        _ready_task(conn, "first")
        _ready_task(conn, "second")
        result = kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        assert result.skipped_paused is True
        assert spawns == []
        assert conn.execute("SELECT COUNT(*) FROM task_runs").fetchone()[0] == 0
        events = _dispatch_events(conn)
        assert len(events) == 1
        assert events[0]["task_id"] == kdr.DISPATCH_PAUSED_EVENT_TASK_ID
        payload = json.loads(events[0]["payload"])
        assert payload["reason"] == "maintenance"
        assert payload["by"] == "tester"

        kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        # R3 contract: two ticks, one pause transition, one event.
        assert len(_dispatch_events(conn)) == 1


def test_two_ticks_recording_the_same_pause_write_one_event(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    kdr.pause_dispatch(by="tester", reason="maintenance")
    writes = []
    original = kdr.record_dispatch_paused

    def spy(conn, state):
        wrote = original(conn, state)
        writes.append(wrote)
        return wrote

    monkeypatch.setattr(kdr, "record_dispatch_paused", spy)
    with kbc.connect() as conn:
        _ready_task(conn, "work")
        kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        assert len(_dispatch_events(conn)) == 1
    assert writes == [True, False]


def test_a_new_pause_after_resume_records_a_second_event(
    kanban_home, all_assignees_spawnable,
):
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    kdr.pause_dispatch(by="tester", reason="maintenance")
    with kbc.connect() as conn:
        _ready_task(conn, "work")
        kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        assert len(_dispatch_events(conn)) == 1

        assert kdr.resume_dispatch() is True
        time.sleep(1.1)
        kdr.pause_dispatch(by="tester", reason="maintenance again")
        kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        events = _dispatch_events(conn)
    assert len(events) == 2
    paused_at = [json.loads(event["payload"])["paused_at"] for event in events]
    assert paused_at[0] != paused_at[1]


def test_pause_survives_a_new_connection(kanban_home, all_assignees_spawnable):
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    kdr.pause_dispatch(by="tester")
    with kbc.connect() as first:
        _ready_task(first, "work")
    with kbc.connect() as second:
        assert kbd.dispatch_once(second, spawn_fn=fake_spawn).skipped_paused is True
    assert spawns == []


def test_without_pause_dispatch_spawns(kanban_home, all_assignees_spawnable):
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        _ready_task(conn, "work")
        result = kbd.dispatch_once(conn, spawn_fn=fake_spawn)
    assert result.skipped_paused is False
    assert len(spawns) == 1


def test_resume_removes_the_pause(kanban_home):
    kdr.pause_dispatch(by="tester")
    assert kdr.read_pause_state() is not None
    assert kdr.resume_dispatch() is True
    assert kdr.read_pause_state() is None
    assert kdr.resume_dispatch() is False


def test_list_live_runs_reports_age_and_skips_dead_pids(kanban_home):
    with kbc.connect() as conn:
        live_id = _ready_task(conn, "live")
        kb.claim_task(conn, live_id, claimer="host:worker")
        conn.execute(
            "UPDATE tasks SET worker_pid = ?, worker_started_at = ? WHERE id = ?",
            (os.getpid(), kbd.UNVERIFIED_WORKER_FINGERPRINT, live_id),
        )
        dead_id = _ready_task(conn, "dead")
        kb.claim_task(conn, dead_id, claimer="host:worker")
        conn.execute(
            "UPDATE tasks SET worker_pid = 999999, worker_started_at = ? WHERE id = ?",
            (kbd.UNVERIFIED_WORKER_FINGERPRINT, dead_id),
        )
        live = kdr.list_live_runs(conn)
    assert [run["task_id"] for run in live] == [live_id]
    assert live[0]["pid"] == os.getpid()
    assert live[0]["host"] == "host"
    assert live[0]["age_seconds"] >= 0
    assert "min" in live[0]["age"]


def test_status_json_reports_pause_and_dying_on_restart(kanban_home, capsys):
    from hermes_cli.kanban import kanban_command
    from hermes_cli.kanban_parser import build_parser

    kdr.pause_dispatch(by="tester", reason="maintenance")
    parser = argparse.ArgumentParser()
    build_parser(parser.add_subparsers())
    args = parser.parse_args(["kanban", "drain", "--status", "--json"])
    assert kanban_command(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["paused"] is True
    assert payload["pause"]["reason"] == "maintenance"
    assert payload["running"] == []
    assert payload["dying_on_restart"] == 0
    assert payload["resume_command"] == "hermes kanban drain --resume"
