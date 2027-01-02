"""The death label reaches what the next worker reads: context, ``runs``, and
the authoritatively-supplied exit facts on ``_end_run``."""

from __future__ import annotations

import time

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_context as ctx
from hermes_cli.kanban_death_cause import DEATH_CAUSE_ENGINE_RESTART, DEATH_CAUSE_WORKER_LOST


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    kb.init_db()
    return home


class _Run:
    death_cause = DEATH_CAUSE_WORKER_LOST
    metadata = {"exit_code": 74}
    error = "managed worker lost\nsecond line"
    ended_at = 1000
    started_at = 900


def test_ctx_death_line_names_cause_exit_error_and_age():
    line = ctx._ctx_death_line(_Run(), now=1000 + 2 * 3600 + 47 * 60)
    assert line == "- morreu antes por: worker_lost (exit 74, managed worker lost) — há 2 h 47"


def test_ctx_death_line_is_silent_without_a_cause():
    class _Alive(_Run):
        death_cause = None

    assert ctx._ctx_death_line(_Alive(), now=1000) is None


def test_prior_attempt_renders_the_death_line(kanban_home):
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="retomar", assignee="alice")
        assert kb.claim_task(conn, tid, claimer="host:worker") is not None
        with kb.write_txn(conn):
            conn.execute("UPDATE task_runs SET started_at = ? WHERE task_id = ?",
                         (int(time.time()) - 100, tid))
        kb._end_run(
            conn, tid, outcome="crashed", error="managed worker lost",
            metadata={"exit_code": 74, "exit_kind": "crash"},
        )
        text = kb.build_worker_context(conn, tid)
    assert "## Prior attempts on this task" in text
    assert "- morreu antes por: worker_lost (exit 74, managed worker lost) — há 0 min" in text


def test_end_run_prefers_the_callers_exit_facts_over_metadata(kanban_home):
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="sinais", assignee="alice")
        kb.claim_task(conn, tid, claimer="host:worker")
        run_id = conn.execute(
            "SELECT current_run_id FROM tasks WHERE id = ?", (tid,),
        ).fetchone()[0]
        kb._end_run(
            conn, tid, outcome="crashed", error="protocol violation",
            metadata={"exit_code": 0, "exit_kind": "clean"},
            exit_code=143, exit_kind="signal",
        )
        stored = conn.execute(
            "SELECT death_cause FROM task_runs WHERE id = ?", (run_id,),
        ).fetchone()[0]
    assert stored == DEATH_CAUSE_ENGINE_RESTART
