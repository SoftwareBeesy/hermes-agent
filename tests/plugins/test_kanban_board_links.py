"""GET /board contract for the desktop "Em andamento" pane.

``board["links"]`` maps a parent task id to the ids of its children, in the order the
links were created (the order that decides first/last child). ``board["blocked_at"]`` is
stamped only on a card that is currently blocked, so the pane can age it from the block
itself (``age`` only covers created/started/completed). Same router-on-bare-FastAPI
harness as the link_tasks/attachments tests.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc


def _load_plugin_router():
    repo_root = Path(__file__).resolve().parents[2]
    plugin_file = repo_root / "plugins" / "kanban" / "dashboard" / "plugin_api.py"
    assert plugin_file.exists(), f"plugin file missing: {plugin_file}"
    spec = importlib.util.spec_from_file_location(
        "hermes_dashboard_plugin_kanban_board_links_test", plugin_file,
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.router


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


@pytest.fixture
def api(kanban_home):
    app = FastAPI()
    app.include_router(_load_plugin_router(), prefix="/api/plugins/kanban")
    return TestClient(app)


def _board_tasks(api):
    board = api.get("/api/plugins/kanban/board").json()
    return board, {task["id"]: task for col in board["columns"] for task in col["tasks"]}


def test_board_links_map_lists_children_in_link_creation_order(kanban_home, api):
    """``links`` keeps the order the links were created: first linked first, then second."""
    conn = kbc.connect()
    try:
        parent = kb.create_task(conn, title="Front")
        first = kb.create_task(conn, title="First child")
        second = kb.create_task(conn, title="Second child")
        loner = kb.create_task(conn, title="Avulso")
        kb.link_tasks(conn, parent_id=parent, child_id=first)
        kb.link_tasks(conn, parent_id=parent, child_id=second)
    finally:
        conn.close()

    board, _ = _board_tasks(api)
    assert board["links"] == {parent: [first, second]}
    assert loner not in board["links"]


def test_board_links_empty_when_no_links(kanban_home, api):
    conn = kbc.connect()
    try:
        kb.create_task(conn, title="Loner")
    finally:
        conn.close()

    board, _ = _board_tasks(api)
    assert board["links"] == {}


def test_board_stamps_blocked_at_only_on_blocked_cards(kanban_home, api):
    conn = kbc.connect()
    try:
        blocked = kb.create_task(conn, title="Esperando voce")
        assert kb.block_task(conn, blocked, reason="preciso de uma decisao", kind="needs_input")
        conn.execute(
            "UPDATE task_events SET created_at = ? WHERE task_id = ? AND kind = 'blocked'",
            (1_700_000_000, blocked),
        )
        conn.commit()
        free = kb.create_task(conn, title="Tocando")
    finally:
        conn.close()

    _, tasks = _board_tasks(api)
    assert tasks[blocked]["blocked_at"] == 1_700_000_000
    assert "blocked_at" not in tasks[free]
