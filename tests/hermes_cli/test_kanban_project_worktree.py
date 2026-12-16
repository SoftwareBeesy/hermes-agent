"""Regressão KBBIRTH1: card vinculado a projeto nasce com worktree materializado.

Cobre os três defeitos do brief:

- ``create_task`` persiste ``<repo>/.worktrees/<id>`` como string, mas o card
  pode nascer ``blocked``/``todo`` e ficar dias sem despacho; o path precisa
  existir como linked worktree já no retorno.
- raiz de projeto obsoleta (inexistente ou não-repo) não pode ancorar o path.
- ``_ensure_git_worktree`` não pode confundir uma pasta vazia dentro do repo
  com um worktree pronto.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_workspace as kbw
from hermes_cli import projects_db as pdb


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    """HERMES_HOME isolado com kanban.db vazio (nunca o ~/.hermes real)."""
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "kanban@example.com"], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Kanban Test"], check=True, capture_output=True, text=True)
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True, text=True)


def _git_out(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
    ).stdout.strip()


def _project(repo: Path) -> str:
    with pdb.connect_closing() as pconn:
        return pdb.create_project(pconn, name="Widget", primary_path=str(repo))


def test_blocked_project_task_materializes_linked_worktree(kanban_home, tmp_path):
    repo = tmp_path / "widget"
    _init_git_repo(repo)
    proj_id = _project(repo)

    with kbc.connect() as conn:
        tid = kb.create_task(
            conn,
            title="Add login",
            project_id=proj_id,
            workspace_kind="worktree",
            initial_status="blocked",
            block_kind="dependency",
            block_reason="blocked at creation pending a human gate",
        )
        task = kb.get_task(conn, tid)

    assert task is not None
    assert task.status == "blocked"
    assert task.project_id == proj_id
    expected = repo / ".worktrees" / tid
    assert task.workspace_path == str(expected)
    assert expected.exists()
    # É o checkout-root de um linked worktree, não uma subpasta do repo.
    assert Path(_git_out(expected, "rev-parse", "--show-toplevel")).resolve() == expected.resolve()
    assert kbw._is_linked_worktree_checkout(expected)
    assert _git_out(expected, "branch", "--show-current") == task.branch_name


def test_missing_project_root_falls_back_to_scratch(kanban_home, tmp_path):
    missing = tmp_path / "gone"
    with pdb.connect_closing() as pconn:
        proj_id = pdb.create_project(pconn, name="Gone", primary_path=str(missing))

    with kbc.connect() as conn:
        tid = kb.create_task(
            conn, title="orphan", project_id=proj_id, initial_status="blocked",
            block_kind="dependency", block_reason="blocked at creation pending a human gate",
        )
        task = kb.get_task(conn, tid)
        created = [e for e in kb.list_events(conn, tid) if e.kind == "created"][-1]

    assert task is not None
    assert task.project_id == proj_id
    assert task.workspace_kind == "scratch"
    assert task.workspace_path is None
    assert not str(task.workspace_path or "").startswith(str(missing))
    assert created.payload["workspace_kind"] == "scratch"
    assert created.payload["project_repo_missing"] == str(missing)


def test_existing_but_non_repo_project_root_falls_back_to_scratch(kanban_home, tmp_path):
    not_a_repo = tmp_path / "plain-dir"
    not_a_repo.mkdir()
    with pdb.connect_closing() as pconn:
        proj_id = pdb.create_project(pconn, name="Plain", primary_path=str(not_a_repo))

    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="plain root", project_id=proj_id)
        task = kb.get_task(conn, tid)

    assert task.workspace_kind == "scratch"
    assert task.workspace_path is None


def test_ensure_git_worktree_empty_subdir_is_materialized(kanban_home, tmp_path):
    repo = tmp_path / "widget"
    _init_git_repo(repo)
    target = repo / "empty-dir"
    target.mkdir()

    created = kbw._ensure_git_worktree(repo, target, "wt/t_empty")

    assert created is True
    assert target.exists()
    assert Path(_git_out(target, "rev-parse", "--show-toplevel")).resolve() == target.resolve()
    assert kbw._is_linked_worktree_checkout(target)
    # Segunda chamada reusa o checkout (na branch certa), sem recriar.
    assert kbw._ensure_git_worktree(repo, target, "wt/t_empty") is False


def test_worktree_without_project_path_stays_unpersisted(kanban_home):
    """Child de decomposição (kind worktree, sem project) não ganha path."""
    with kbc.connect() as conn:
        child = kb.create_task(
            conn, title="decompose child", workspace_kind="worktree", initial_status="blocked",
            block_kind="dependency", block_reason="blocked at creation pending a human gate",
        )
        scratch = kb.create_task(conn, title="plain")
        child_task = kb.get_task(conn, child)
        scratch_task = kb.get_task(conn, scratch)

    assert child_task.workspace_kind == "worktree"
    assert child_task.workspace_path is None
    assert child_task.branch_name is None
    assert scratch_task.workspace_kind == "scratch"
    assert scratch_task.workspace_path is None
