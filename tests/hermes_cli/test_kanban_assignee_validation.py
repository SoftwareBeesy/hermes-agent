"""Create/assign must reject an assignee no lane can spawn (DSPGATE1/R2).

The dispatcher records such a card in ``skipped_nonspawnable`` and leaves it in
``ready`` forever. The write boundary refuses it instead, using the dispatcher's
own criterion (normalized name + ``profiles_run_elsewhere.profile_exists_here``).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hermes_cli import kanban as kc
from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli.kanban_assignee import validate_assignee

GHOST = "ghost-lane"


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for var in ("HERMES_KANBAN_TASK", "HERMES_KANBAN_RUN_ID", "HERMES_KANBAN_BOARD",
                "HERMES_KANBAN_HOME", "HERMES_KANBAN_DB"):
        monkeypatch.delenv(var, raising=False)
    kb._INITIALIZED_PATHS.clear()
    kb.init_db()
    return home


def _task_count() -> int:
    with kbc.connect() as conn:
        return len(kb.list_tasks(conn, limit=100))


def test_existing_profile_and_unassigned_are_allowed(kanban_home):
    assert validate_assignee("default") is None
    assert validate_assignee("Default") is None
    assert validate_assignee(None) is None
    assert validate_assignee("   ") is None


def test_unknown_assignee_names_the_fix(kanban_home):
    refusal = validate_assignee(GHOST)
    assert refusal is not None
    assert GHOST in refusal
    assert "external_assignees" in refusal


def test_external_assignee_list_is_accepted(kanban_home):
    config = {"kanban": {"external_assignees": [GHOST, "Other-Host"]}}
    assert validate_assignee(GHOST, config=config) is None
    assert validate_assignee("other-host", config=config) is None
    assert validate_assignee("not-listed", config=config) is not None


def test_comma_separated_external_assignees_are_accepted(kanban_home):
    config = {"kanban": {"external_assignees": f"{GHOST}, other-host"}}
    assert validate_assignee(GHOST, config=config) is None
    assert validate_assignee("other-host", config=config) is None


def test_live_named_profile_is_accepted(kanban_home):
    profile_dir = kanban_home / "profiles" / "worker"
    profile_dir.mkdir(parents=True)
    (profile_dir / "config.yaml").write_text("profile: worker\n", encoding="utf-8")
    assert validate_assignee("Worker") is None


def test_kanban_create_refuses_unknown_assignee_without_writing(kanban_home):
    from tools import kanban_tools as kt
    out = kt._handle_create({"title": "ghost card", "assignee": GHOST})
    payload = json.loads(out)
    assert set(payload) == {"error"}
    assert GHOST in payload["error"]
    assert _task_count() == 0


def test_kanban_create_accepts_external_assignee(kanban_home):
    from tools import kanban_tools as kt
    (kanban_home / "config.yaml").write_text(
        f"kanban:\n  external_assignees:\n    - {GHOST}\n", encoding="utf-8",
    )
    out = kt._handle_create({"title": "external card", "assignee": GHOST})
    payload = json.loads(out)
    assert payload["ok"] is True


def test_kanban_assign_refuses_unknown_assignee_without_mutation(kanban_home):
    from tools import kanban_tools as kt
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="owned card", assignee="default")
    out = kt._handle_assign({"task_id": tid, "assignee": GHOST})
    payload = json.loads(out)
    assert set(payload) == {"error"}
    assert GHOST in payload["error"]
    with kbc.connect() as conn:
        assert kb.get_task(conn, tid).assignee == "default"


def test_cli_create_refuses_unknown_assignee(kanban_home):
    out = kc.run_slash(f"create 'ghost card' --assignee {GHOST}")
    assert "unknown assignee" in out
    assert _task_count() == 0


def test_cli_assign_refuses_unknown_assignee(kanban_home):
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="owned card", assignee="default")
    out = kc.run_slash(f"assign {tid} {GHOST}")
    assert "unknown assignee" in out
    with kbc.connect() as conn:
        assert kb.get_task(conn, tid).assignee == "default"


def test_cli_reassign_refuses_unknown_assignee(kanban_home):
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="owned card", assignee="default")
    out = kc.run_slash(f"reassign {tid} {GHOST}")
    assert "unknown assignee" in out
    with kbc.connect() as conn:
        assert kb.get_task(conn, tid).assignee == "default"
