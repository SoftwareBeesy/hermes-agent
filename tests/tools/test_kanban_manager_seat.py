"""Manager-seat kanban surface (MGRSEAT1).

Covers the three manager-seat additions and, above all, that the worker fence
never moved:

* ``kanban_assign`` assigns/reassigns, including cross-board, and leaves the
  arm's-length record on the origin card.
* a cross-board write (``board=`` pointing at another board) is refused when it
  does not name ``origin_task_id`` and the destination is left untouched.
* ``kanban_list(boards=[...])`` reads several boards in one call, tagging rows.
* a dispatched worker still cannot assign/list and still cannot write to
  another board: ``board=`` is resolved through the dispatcher pin.
"""
from __future__ import annotations

import json

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc


@pytest.fixture
def boards(monkeypatch, tmp_path):
    """Two isolated boards on a temp kanban home; manager session sits on origem."""
    kanban_home = tmp_path / "kanban_home"
    kanban_home.mkdir()
    home = tmp_path / "hermes_home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_KANBAN_HOME", str(kanban_home))
    for var in (
        "HERMES_KANBAN_DB",
        "HERMES_KANBAN_BOARD",
        "HERMES_KANBAN_TASK",
        "HERMES_KANBAN_RUN_ID",
        "HERMES_KANBAN_WORKSPACES_ROOT",
        "HERMES_KANBAN_ATTACHMENTS_ROOT",
        "HERMES_DELEGATED_CHILD_CONTEXT",
    ):
        monkeypatch.delenv(var, raising=False)
    kb._INITIALIZED_PATHS.clear()
    kb.create_board("origem")
    kb.create_board("destino")
    # The manager session's own board is origem: no env pin, just the current board.
    kb.set_current_board("origem")
    return tmp_path


def _create(board: str, title: str, assignee=None) -> str:
    conn = kbc.connect(board=board)
    try:
        return kb.create_task(conn, title=title, assignee=assignee)
    finally:
        conn.close()


def _assignee(board: str, tid: str):
    conn = kbc.connect(board=board)
    try:
        task = kb.get_task(conn, tid)
        return task.assignee if task else None
    finally:
        conn.close()


def _comments(board: str, tid: str):
    conn = kbc.connect(board=board)
    try:
        return kb.list_comments(conn, tid)
    finally:
        conn.close()


def test_manager_seat_assigns_across_board_and_records_origin(boards):
    from tools import kanban_tools as kt

    a = _create("origem", "origin-card", assignee="old-owner")
    b = _create("destino", "destination-card")
    a_before = _assignee("origem", a)

    out = json.loads(kt._handle_assign({
        "task_id": b, "assignee": "framework-dev",
        "board": "destino", "origin_task_id": a,
    }))

    assert out.get("ok"), out
    assert _assignee("destino", b) == "framework-dev"
    bodies = [c.body for c in _comments("origem", a)]
    assert any(
        "board=destino" in body and "tool=kanban_assign" in body
        and "assignee=framework-dev" in body
        for body in bodies
    ), bodies
    # Nothing was written to the origin card's assignee / the wrong board.
    assert _assignee("origem", a) == a_before


def test_assign_cross_board_without_origin_is_refused(boards):
    from tools import kanban_tools as kt

    _create("origem", "origin-card", assignee="old-owner")
    b = _create("destino", "destination-card")

    out = json.loads(kt._handle_assign({
        "task_id": b, "assignee": "framework-dev", "board": "destino",
    }))

    assert out.get("error"), out
    assert "origin_task_id" in out["error"]
    assert _assignee("destino", b) is None


def test_assign_same_board_needs_no_origin(boards):
    from tools import kanban_tools as kt

    a = _create("origem", "same-board-card", assignee="old-owner")

    out = json.loads(kt._handle_assign({"task_id": a, "assignee": "framework-dev"}))

    assert out.get("ok"), out
    assert _assignee("origem", a) == "framework-dev"


def test_worker_does_not_have_manager_tools(boards, monkeypatch):
    from tools import kanban_tools as kt

    a = _create("origem", "worker-card", assignee="test-worker")
    monkeypatch.setenv("HERMES_KANBAN_TASK", a)

    assign_out = json.loads(kt._handle_assign({"task_id": a, "assignee": "framework-dev"}))
    assert "orchestrator-only" in assign_out.get("error", ""), assign_out

    list_out = json.loads(kt._handle_list({}))
    assert "orchestrator-only" in list_out.get("error", ""), list_out


def test_worker_comment_on_other_board_still_refused(boards, monkeypatch):
    """The fence did not open: a worker's board=destino resolves through its pin."""
    from tools import kanban_tools as kt

    a = _create("origem", "worker-card", assignee="test-worker")
    b = _create("destino", "destination-card")
    monkeypatch.setenv("HERMES_KANBAN_TASK", a)
    monkeypatch.setenv("HERMES_KANBAN_DB", str(kb.kanban_db_path(board="origem")))

    out = json.loads(kt._handle_comment({
        "task_id": b, "board": "destino", "body": "tentativa",
    }))

    assert "unknown task" in out.get("error", ""), out
    assert _comments("destino", b) == []


def test_multi_board_list_tags_rows(boards):
    from tools import kanban_tools as kt

    a = _create("origem", "origin-task")
    b = _create("destino", "destination-task")

    out = json.loads(kt._handle_list({"boards": ["origem", "destino"]}))

    assert out.get("boards") == ["origem", "destino"], out
    by_board: dict[str, list[str]] = {}
    for row in out["tasks"]:
        by_board.setdefault(row["board"], []).append(row["id"])
    assert a in by_board["origem"], by_board
    assert b in by_board["destino"], by_board

    too_many = json.loads(kt._handle_list({"boards": [f"b{i}" for i in range(9)]}))
    assert too_many.get("error"), too_many
    assert "8" in too_many["error"]
