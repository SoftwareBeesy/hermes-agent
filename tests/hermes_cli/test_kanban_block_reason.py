"""Regression coverage for the "blocked card without a reason" entry door.

A ``blocked`` card means "a human must act"; it must name *what kind* of wait
and *why*. The kernel now enforces that at ``create_task(initial_status=
"blocked")`` and at ``block_task`` (reason required), and the CLI, MCP tool and
swarm root carry the contract through. A card that merely waits on an open
parent still uses ``parents`` (``todo`` + ``dependency_wait``).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from hermes_cli import kanban as kc
from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_dispatch as kbd


@pytest.fixture
def kanban_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_KANBAN_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    from hermes_cli import profiles_run_elsewhere

    monkeypatch.setattr(profiles_run_elsewhere, "profile_exists_here", lambda name: True)
    kb._INITIALIZED_PATHS.clear()
    kb.init_db()
    return home


def _last_blocked_event(conn, tid):
    events = [e for e in kb.list_events(conn, tid) if e.kind == "blocked"]
    assert events, "expected a blocked event"
    return events[-1]


def _running_task(conn, title: str = "t", parents=()) -> str:
    tid = kb.create_task(conn, title=title, assignee="worker", parents=tuple(parents))
    with kb.write_txn(conn):
        conn.execute("UPDATE tasks SET status='ready' WHERE id=?", (tid,))
    assert kb.claim_task(conn, tid, claimer="worker") is not None
    return tid


def _parser():
    root = argparse.ArgumentParser(prog="hermes")
    kc.build_parser(root.add_subparsers())
    return root


# ---------------------------------------------------------------------------
# create_task: blocked requires kind + reason
# ---------------------------------------------------------------------------


def test_create_blocked_without_kind_raises(kanban_home: Path) -> None:
    with kbc.connect_closing() as conn:
        with pytest.raises(ValueError, match="block_kind"):
            kb.create_task(conn, title="t", initial_status="blocked")


def test_create_blocked_without_reason_raises(kanban_home: Path) -> None:
    with kbc.connect_closing() as conn:
        with pytest.raises(ValueError, match="reason"):
            kb.create_task(
                conn, title="t", initial_status="blocked", block_kind="needs_input")
        with pytest.raises(ValueError, match="reason"):
            kb.create_task(
                conn, title="t", initial_status="blocked",
                block_kind="needs_input", block_reason="   ")


def test_create_blocked_with_invalid_kind_raises(kanban_home: Path) -> None:
    with kbc.connect_closing() as conn, pytest.raises(ValueError, match="block_kind"):
        kb.create_task(
            conn, title="t", initial_status="blocked",
            block_kind="bogus", block_reason="why")


def test_create_block_kind_without_blocked_status_raises(kanban_home: Path) -> None:
    with kbc.connect_closing() as conn:
        with pytest.raises(ValueError, match="require initial_status"):
            kb.create_task(conn, title="t", block_kind="needs_input", block_reason="why")


def test_create_blocked_valid_records_typed_reason(kanban_home: Path) -> None:
    with kbc.connect_closing() as conn:
        tid = kb.create_task(
            conn, title="t", initial_status="blocked",
            block_kind="needs_input", block_reason="needs the Carlos API key")
        task = kb.get_task(conn, tid)
        assert task.status == "blocked"
        assert task.block_kind == "needs_input"
        assert task.block_recurrences == 1
        payload = _last_blocked_event(conn, tid).payload
        assert payload["reason"] == "needs the Carlos API key"
        assert payload["kind"] == "needs_input"
        assert payload["reason"] != "initial_status"


def test_create_waiting_on_parent_lands_todo(kanban_home: Path) -> None:
    with kbc.connect_closing() as conn:
        parent = kb.create_task(conn, title="parent")
        child = kb.create_task(conn, title="child", parents=[parent])
        assert kb.get_task(conn, child).status == "todo"
        kinds = [e.kind for e in kb.list_events(conn, child)]
        assert "dependency_wait" in kinds


# ---------------------------------------------------------------------------
# block_task: reason required for every block
# ---------------------------------------------------------------------------


def test_block_task_requires_reason(kanban_home: Path) -> None:
    with kbc.connect_closing() as conn:
        tid = _running_task(conn)
        with pytest.raises(ValueError, match="reason is required"):
            kb.block_task(conn, tid)
        with pytest.raises(ValueError, match="reason is required"):
            kb.block_task(conn, tid, reason="   ")
        assert kb.get_task(conn, tid).status == "running"


def test_block_task_with_reason_transitions_and_records_payload(kanban_home: Path) -> None:
    with kbc.connect_closing() as conn:
        tid = _running_task(conn)
        assert kb.block_task(conn, tid, reason="waiting on reviewer")
        assert kb.get_task(conn, tid).status == "blocked"
        assert _last_blocked_event(conn, tid).payload["reason"] == "waiting on reviewer"


def test_block_task_dependency_with_open_parent_waits_in_todo(kanban_home: Path) -> None:
    with kbc.connect_closing() as conn:
        parent = kb.create_task(conn, title="parent")
        tid = kb.create_task(conn, title="child", parents=[parent], assignee="worker")
        with kb.write_txn(conn):
            conn.execute("UPDATE tasks SET status='ready' WHERE id=?", (tid,))
        assert kb.block_task(conn, tid, reason="parent work is still open", kind="dependency")
        assert kb.get_task(conn, tid).status == "todo"
        assert any(e.kind == "dependency_wait" for e in kb.list_events(conn, tid))


# ---------------------------------------------------------------------------
# CLI surface
# ---------------------------------------------------------------------------


def test_cli_create_blocked_without_flags_fails(kanban_home: Path, capsys) -> None:
    rc = kc._cmd_create(_parser().parse_args(
        ["kanban", "create", "probe", "--initial-status", "blocked"]))
    assert rc == 2
    assert "block_kind" in capsys.readouterr().err


def test_cli_create_blocked_with_flags_succeeds(kanban_home: Path, capsys) -> None:
    rc = kc._cmd_create(_parser().parse_args([
        "kanban", "create", "probe", "--initial-status", "blocked",
        "--block-kind", "capability", "--block-reason", "no build runner",
    ]))
    assert rc == 0, capsys.readouterr().err
    with kbc.connect_closing() as conn:
        task = kb.list_tasks(conn)[-1]
        assert (task.status, task.block_kind) == ("blocked", "capability")


def test_cli_block_without_reason_fails(kanban_home: Path, capsys) -> None:
    rc = kc._cmd_block(_parser().parse_args(["kanban", "block", "t-missing"]))
    assert rc != 0
    assert "reason is required" in capsys.readouterr().err


def test_cli_block_with_reason_succeeds(kanban_home: Path, capsys) -> None:
    with kbc.connect_closing() as conn:
        tid = _running_task(conn)
    rc = kc._cmd_block(_parser().parse_args(["kanban", "block", tid, "waiting", "on", "ops"]))
    assert rc == 0, capsys.readouterr().err
    with kbc.connect_closing() as conn:
        assert kb.get_task(conn, tid).status == "blocked"


# ---------------------------------------------------------------------------
# MCP tool surface
# ---------------------------------------------------------------------------


def test_tool_create_blocked_without_reason_is_tool_error(kanban_home: Path) -> None:
    from tools import kanban_tools as kt
    out = json.loads(kt._handle_create({
        "title": "probe", "assignee": "worker",
        "initial_status": "blocked", "block_kind": "needs_input",
    }))
    assert out.get("error"), out
    assert "reason" in out["error"]
    with kbc.connect_closing() as conn:
        assert kb.list_tasks(conn) == []


def test_tool_create_blocked_with_kind_and_reason(kanban_home: Path) -> None:
    from tools import kanban_tools as kt
    out = json.loads(kt._handle_create({
        "title": "probe", "assignee": "worker",
        "initial_status": "blocked",
        "block_kind": "needs_input",
        "block_reason": "awaiting the Carlos API key",
    }))
    assert out.get("ok") is True, out
    with kbc.connect_closing() as conn:
        task = kb.get_task(conn, out["task_id"])
        assert (task.status, task.block_kind) == ("blocked", "needs_input")
        payload = _last_blocked_event(conn, task.id).payload
        assert payload["reason"] == "awaiting the Carlos API key"
        assert payload["kind"] == "needs_input"


# ---------------------------------------------------------------------------
# failure breaker: gives the block a kind
# ---------------------------------------------------------------------------


def test_failure_breaker_blocks_with_needs_input(kanban_home: Path) -> None:
    """A breaker trip waits on a human, so the card must carry ``needs_input``.

    The breaker keeps its own audit trail (``gave_up`` + ``last_failure_error``)
    and emits no extra ``blocked`` event, but a ``blocked`` status without a
    ``block_kind`` reads as an unexplained block on the board.
    """
    with kbc.connect_closing() as conn:
        tid = _running_task(conn)
        assert kbd._record_task_failure(
            conn, tid, "worker crashed", outcome="crashed",
            failure_limit=1, release_claim=True, end_run=True,
        )
        card = kb.get_task(conn, tid)
        assert (card.status, card.block_kind) == ("blocked", "needs_input")

        gave_up = [e for e in kb.list_events(conn, tid) if e.kind == "gave_up"]
        assert gave_up, "breaker must keep its gave_up audit event"
        assert gave_up[-1].payload["error"] == "worker crashed"
        assert not [e for e in kb.list_events(conn, tid) if e.kind == "blocked"]
