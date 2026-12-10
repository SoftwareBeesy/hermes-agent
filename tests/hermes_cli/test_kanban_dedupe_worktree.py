"""Regressão KBNBIRTH2 B3: título repetido no mesmo worktree reusa o card vivo.

A ref inválida (B1/B2) fazia o dispatcher falhar; o usuário recriava o card com
o mesmo título e cada tentativa virava outro card/worktree. A dedupe devolve o
card vivo, e rearma um card bloqueado por falha de workspace preservando o erro
no histórico de eventos.
"""

from __future__ import annotations

import subprocess

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import projects_db as pdb


@pytest.fixture
def fresh_home(tmp_path, monkeypatch):
    home = tmp_path / "hermes_home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    for var in (
        "HERMES_KANBAN_DB",
        "HERMES_KANBAN_WORKSPACES_ROOT",
        "HERMES_KANBAN_HOME",
        "HERMES_KANBAN_BOARD",
        "HERMES_KANBAN_DEDUPE",
        "HERMES_KANBAN_DEDUPE_HOURS",
    ):
        monkeypatch.delenv(var, raising=False)
    try:
        import hermes_constants

        hermes_constants._cached_default_hermes_root = None  # type: ignore[attr-defined]
    except Exception:
        pass
    kb._INITIALIZED_PATHS.clear()
    return home


def _git(repo, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True,
    )
    return proc.stdout.strip()


def _init_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test")
    (path / "README.md").write_text("hello\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-q", "-m", "init")
    return path


@pytest.fixture
def project(tmp_path):
    repo = _init_repo(tmp_path / "repo")
    with pdb.connect_closing() as conn:
        pid = pdb.create_project(
            conn, name="CallCenter BI", slug="ccbi", primary_path=str(repo),
        )
    return repo, pid


def _count(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0])


def test_duplicate_title_reuses_live_worktree_card(fresh_home, project):
    _repo, pid = project
    with kbc.connect_closing() as conn:
        first = kb.create_task(
            conn, title="Corrige filtro de clientes — ação", assignee="worker",
            project_id=pid, workspace_kind="worktree",
        )
        second = kb.create_task(
            conn, title="corrige filtro de clientes - acao", assignee="worker",
            project_id=pid, workspace_kind="worktree",
        )

        assert second == first
        assert _count(conn) == 1
        kinds = [event.kind for event in kb.list_events(conn, first)]
        assert "dedupe" in kinds
        dedupe = [e for e in kb.list_events(conn, first) if e.kind == "dedupe"][-1]
        assert dedupe.payload["reused_task_id"] == first


def test_dedupe_outside_window_creates_new_card(fresh_home, project):
    _repo, pid = project
    with kbc.connect_closing() as conn:
        first = kb.create_task(
            conn, title="Tarefa repetida", assignee="worker",
            project_id=pid, workspace_kind="worktree",
        )
        conn.execute(
            "UPDATE tasks SET created_at = created_at - ? WHERE id = ?",
            (13 * 3600, first),
        )
        second = kb.create_task(
            conn, title="Tarefa repetida", assignee="worker",
            project_id=pid, workspace_kind="worktree",
        )

        assert second != first
        assert _count(conn) == 2


def test_dedupe_can_be_disabled(fresh_home, project, monkeypatch):
    _repo, pid = project
    monkeypatch.setenv("HERMES_KANBAN_DEDUPE", "0")
    with kbc.connect_closing() as conn:
        first = kb.create_task(
            conn, title="Tarefa repetida", assignee="worker",
            project_id=pid, workspace_kind="worktree",
        )
        second = kb.create_task(
            conn, title="Tarefa repetida", assignee="worker",
            project_id=pid, workspace_kind="worktree",
        )

        assert second != first
        assert _count(conn) == 2


def test_dedupe_does_not_apply_to_dir_cards(fresh_home, project):
    _repo, pid = project
    with kbc.connect_closing() as conn:
        first = kb.create_task(
            conn, title="Tarefa repetida", assignee="worker",
            project_id=pid, workspace_kind="dir",
        )
        second = kb.create_task(
            conn, title="Tarefa repetida", assignee="worker",
            project_id=pid, workspace_kind="dir",
        )

        assert second != first
        assert _count(conn) == 2


def test_workspace_blocked_duplicate_rearms_and_keeps_error(fresh_home, project):
    _repo, pid = project
    with kbc.connect_closing() as conn:
        first = kb.create_task(
            conn, title="Falha de workspace", assignee="worker",
            project_id=pid, workspace_kind="worktree",
        )
        conn.execute(
            "UPDATE tasks SET status = 'blocked', "
            "last_failure_error = 'workspace: git worktree add falhou', "
            "consecutive_failures = 3 WHERE id = ?", (first,),
        )
        reused = kb.create_task(
            conn, title="Falha de workspace", assignee="worker",
            project_id=pid, workspace_kind="worktree",
        )

        assert reused == first
        task = kb.get_task(conn, first)
        assert task.status == "ready"
        assert task.last_failure_error is None
        assert task.consecutive_failures == 0

        events = kb.list_events(conn, first)
        assert [e.kind for e in events].count("blocked") >= 1
        blocked = [e for e in events if e.kind == "blocked"][-1]
        assert blocked.payload["reason"] == "dedupe_rearm"
        assert "workspace: git worktree add falhou" in blocked.payload["error"]
        assert "unblocked" in [e.kind for e in events]
        assert "dedupe" in [e.kind for e in events]
