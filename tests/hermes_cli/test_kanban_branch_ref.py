"""Regressão KBNBIRTH2 B1/B2: ref de branch sempre válida para o git.

Um título com ``.``/``..``/``@{``/espaço/acento gerava ``git worktree add`` com
ref inválida; o dispatcher então falhava e um novo card era criado a cada
tentativa (B3). Aqui provamos que o ref gerado passa em
``git check-ref-format --branch`` e que o worktree normaliza refs herdadas.
"""

from __future__ import annotations

import shutil
import subprocess

import pytest

from hermes_cli import kanban_db_workspace as kbw
from hermes_cli import projects_db as pdb


def _project(slug: str = "ccbi", name: str = "CallCenter BI") -> pdb.Project:
    return pdb.Project(id="p_1", slug=slug, name=name, created_at=0)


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


@pytest.mark.skipif(shutil.which("git") is None, reason="git ausente")
def test_measured_title_generates_exact_ref():
    project = _project()
    title = "Fix main: CallCenter-BI customersFilters"
    branch = pdb.branch_name_for(project, "t_dc5b7b36", title=title)

    assert branch == "ccbi/t_dc5b7b36-fix-main-callcenter-bi-customersfilters"
    assert pdb.branch_ref_error(branch) is None
    subprocess.run(
        ["git", "check-ref-format", "--branch", branch], check=True,
    )


@pytest.mark.parametrize("title", [
    "Corrige filtro de clientes.",
    "a..b",
    "x@{y",
    "Feature/Com Espaço",
    "NÃO OBRIGATÓRIO",
    "ação — é",
    "foo.lock",
    ".hidden",
    "a//b",
    "-leading",
    "🚀 deploy",
    "A" * 200,
])
@pytest.mark.skipif(shutil.which("git") is None, reason="git ausente")
def test_generated_ref_is_git_valid(title):
    branch = pdb.branch_name_for(_project(), "t_abc123", title=title)

    assert branch, f"título {title!r} não pode gerar ref vazio"
    assert len(branch) <= 100
    assert branch == branch.lower()
    assert pdb.branch_ref_error(branch) is None
    subprocess.run(
        ["git", "check-ref-format", "--branch", branch],
        check=True, capture_output=True, text=True,
    )


def test_sanitize_is_idempotent_and_reports_invalid():
    for raw in ("foo.", "a..b", "x@{y", "a b", "A/B", "x.lock", ".hidden", "a//b"):
        once = pdb.sanitize_branch_name(raw)
        assert pdb.sanitize_branch_name(once) == once
        assert pdb.branch_ref_error(once) is None


@pytest.mark.skipif(shutil.which("git") is None, reason="git ausente")
def test_prepare_project_worktree_sanitizes_incoming_ref(tmp_path, caplog):
    repo = _init_repo(tmp_path / "repo")

    _workspace, branch, materialized = kbw.prepare_project_worktree(
        project_obj=_project(),
        project_repo=str(repo),
        workspace_kind="worktree",
        workspace_path=None,
        branch_name="Feature/Foo.",
        task_id="t_demo",
        title="não importa",
    )

    assert branch == "Feature/Foo"
    assert materialized is not None and materialized.created is True
    assert _git(materialized.target, "rev-parse", "--abbrev-ref", "HEAD") == "Feature/Foo"
    assert pdb.branch_ref_error(branch) is None
    assert any("normalizada" in rec.getMessage() for rec in caplog.records)


def test_ensure_git_worktree_rejects_invalid_ref_by_name(tmp_path):
    repo = _init_repo(tmp_path / "repo")
    with pytest.raises(RuntimeError) as exc:
        kbw._ensure_git_worktree(repo, repo / ".worktrees" / "bad", "bad..ref")

    message = str(exc.value)
    assert "branch_name inválido" in message
    assert "bad..ref" in message
    assert "fatal:" not in message
