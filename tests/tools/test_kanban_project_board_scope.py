"""A project tab is a wall: kanban tools reach only the project's linked board.

Regression for the project-board wall. Every kanban tool declares ``board``; the dispatcher
injects the calling session id as ``task_id``. When that session resolves to a project with a
``board_slug``, an omitted board defaults to the wall and an explicit board outside it is
refused before the handler runs. An unscoped caller (CLI, cron) keeps the old behaviour.
"""

import json

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import projects_db as pdb
from tools import kanban_tools as kt
from tools.terminal_tool import clear_task_env_overrides, register_task_env_overrides

SESSION = "sess-wall"
ALPHA_BOARD = "alpha-board"
BETA_BOARD = "beta-board"


@pytest.fixture
def boards():
    kb.create_board(ALPHA_BOARD)
    kb.create_board(BETA_BOARD)


def _scoped_session(tmp_path, *, board_slug=ALPHA_BOARD, name="Alpha"):
    path = tmp_path / name.lower()
    path.mkdir()
    with pdb.connect_closing() as conn:
        pdb.create_project(conn, name=name, primary_path=str(path), board_slug=board_slug)
    register_task_env_overrides(SESSION, {"cwd": str(path), "cwd_source": "session"})
    return str(path)


def _write_kanban_config(text):
    from hermes_constants import get_hermes_home

    home = get_hermes_home()
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text(text, encoding="utf-8")


def _titles_on(board):
    with kbc.connect(board=board) as conn:
        return {task.title for task in kb.list_tasks(conn)}


def _create(title, **extra):
    return kt._handle_create({"title": title, "assignee": "worker", **extra}, task_id=SESSION)


def test_omitted_board_defaults_to_the_project_wall(boards, tmp_path):
    _scoped_session(tmp_path)
    try:
        result = _create("inside the wall")
    finally:
        clear_task_env_overrides(SESSION)

    payload = json.loads(result)
    assert payload["ok"] is True
    assert "inside the wall" in _titles_on(ALPHA_BOARD)
    assert "inside the wall" not in _titles_on(BETA_BOARD)


def test_explicit_wall_board_is_allowed(boards, tmp_path):
    _scoped_session(tmp_path)
    try:
        result = _create("explicit wall", board=ALPHA_BOARD)
    finally:
        clear_task_env_overrides(SESSION)

    assert json.loads(result)["ok"] is True
    assert "explicit wall" in _titles_on(ALPHA_BOARD)


def test_other_project_board_is_refused_before_the_handler(boards, tmp_path):
    _scoped_session(tmp_path)
    try:
        result = _create("leaked", board=BETA_BOARD)
    finally:
        clear_task_env_overrides(SESSION)

    assert "kanban_create refused" in result
    assert ALPHA_BOARD in result
    assert "leaked" not in _titles_on(BETA_BOARD)
    assert "leaked" not in _titles_on(ALPHA_BOARD)


def test_default_board_is_refused_when_the_project_has_a_wall(boards, tmp_path):
    _scoped_session(tmp_path)
    try:
        result = _create("off the wall", board="default")
    finally:
        clear_task_env_overrides(SESSION)

    assert "kanban_create refused" in result
    assert "off the wall" not in _titles_on("default")


def test_project_without_a_board_reaches_only_default(boards, tmp_path):
    _scoped_session(tmp_path, board_slug=None, name="Pathless")
    try:
        allowed = _create("on default", board="default")
        refused = _create("on beta", board=BETA_BOARD)
    finally:
        clear_task_env_overrides(SESSION)

    assert json.loads(allowed)["ok"] is True
    assert "on default" in _titles_on("default")
    assert "no board linked" in refused
    assert "on beta" not in _titles_on(BETA_BOARD)


def test_scope_false_reopens_other_project_boards(boards, tmp_path):
    _write_kanban_config("kanban:\n  project_board_scope: false\n")
    _scoped_session(tmp_path)
    try:
        result = _create("cross board", board=BETA_BOARD)
    finally:
        clear_task_env_overrides(SESSION)

    assert json.loads(result)["ok"] is True
    assert "cross board" in _titles_on(BETA_BOARD)


def test_missing_key_defaults_to_the_wall(boards, tmp_path):
    _write_kanban_config("kanban:\n  auto_subscribe_on_create: self\n")
    _scoped_session(tmp_path)
    try:
        result = _create("default wall")
    finally:
        clear_task_env_overrides(SESSION)

    payload = json.loads(result)
    assert payload["ok"] is True
    assert "default wall" in _titles_on(ALPHA_BOARD)
    assert "default wall" not in _titles_on(BETA_BOARD)


def test_unscoped_caller_keeps_explicit_board_access(boards):
    result = kt._handle_create(
        {"title": "cli card", "assignee": "worker", "board": BETA_BOARD}, task_id="unscoped"
    )

    assert json.loads(result)["ok"] is True
    assert "cli card" in _titles_on(BETA_BOARD)


def test_owner_name_is_named_in_the_refusal(boards, tmp_path):
    _scoped_session(tmp_path)
    beta_path = tmp_path / "beta"
    beta_path.mkdir()
    with pdb.connect_closing() as conn:
        pdb.create_project(
            conn, name="Beta Team", slug="beta-team", primary_path=str(beta_path),
            board_slug=BETA_BOARD,
        )
    try:
        result = _create("nope", board=BETA_BOARD)
    finally:
        clear_task_env_overrides(SESSION)

    assert "Beta Team" in result
    assert "beta-team" in result
