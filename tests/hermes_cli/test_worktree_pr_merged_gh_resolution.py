"""Reclaim sweep's ``gh pr list`` must not be decided by a fleet PATH shim.

Regression for card t_3e26148e: with the bot shim first on PATH and the real ``gh`` in an
absolute install dir, ``_worktree_branch_pr_merged`` has to read the merged PR; with only the
refusing shim it still fails safe toward False.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from hermes_cli import worktree_ops


def _write_exe(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture
def worktree(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, capture_output=True, check=False)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo, capture_output=True, check=False)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, capture_output=True, check=False)
    (repo / "README.md").write_text("# Test Repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, capture_output=True, check=False)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=repo, capture_output=True, check=False)
    (repo / ".worktrees").mkdir()
    wt = repo / ".worktrees" / "feature"
    subprocess.run(
        ["git", "worktree", "add", str(wt), "-b", "hermes/feature", "HEAD"],
        cwd=repo, capture_output=True, check=False,
    )
    return repo, wt


def _install_refusing_shim(tmp_path, marker):
    body = (
        f"#!{sys.executable}\n"
        "from pathlib import Path\n"
        "import sys\n"
        f"Path({str(marker)!r}).write_text('ran', encoding='utf-8')\n"
        "sys.stderr.write('gh (wrapper de bot): recusado - GH_TOKEN vazio.\\n')\n"
        "sys.exit(2)\n"
    )
    return _write_exe(tmp_path / "shim" / "gh", body)


def _install_gh(path, stdout, exit_code):
    body = (
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.stdout.write({stdout!r})\n"
        f"sys.exit({exit_code})\n"
    )
    return _write_exe(path, body)


def _path_with_first(monkeypatch, first_dir):
    monkeypatch.setenv("PATH", os.pathsep.join([str(first_dir), os.environ["PATH"]]))


@pytest.mark.platforms("linux")
def test_refusing_shim_first_on_path_is_bypassed_for_absolute_real_gh(worktree, tmp_path, monkeypatch):
    _repo, wt = worktree
    marker = tmp_path / "shim-ran"
    shim = _install_refusing_shim(tmp_path, marker)
    real = _install_gh(tmp_path / "real" / "gh", '[{"number": 117}]', 0)
    monkeypatch.setattr(worktree_ops, "_gh_candidate_dirs", lambda: (str(real.parent),))
    _path_with_first(monkeypatch, shim.parent)

    assert worktree_ops._worktree_branch_pr_merged(str(wt)) is True
    assert not marker.exists(), "the PATH shim must never be executed"


@pytest.mark.platforms("linux")
def test_only_refusing_shim_fails_safe_without_raising(worktree, tmp_path, monkeypatch):
    _repo, wt = worktree
    marker = tmp_path / "shim-ran"
    shim = _install_refusing_shim(tmp_path, marker)
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(worktree_ops, "_gh_candidate_dirs", lambda: (str(empty),))
    _path_with_first(monkeypatch, shim.parent)

    assert worktree_ops._worktree_branch_pr_merged(str(wt)) is False


@pytest.mark.platforms("linux")
def test_absolute_gh_nonzero_exit_fails_safe(worktree, tmp_path, monkeypatch):
    _repo, wt = worktree
    failing = _install_gh(tmp_path / "real" / "gh", "", 1)
    monkeypatch.setattr(worktree_ops, "_gh_candidate_dirs", lambda: (str(failing.parent),))
    shim = _install_refusing_shim(tmp_path, tmp_path / "shim-ran")
    _path_with_first(monkeypatch, shim.parent)

    assert worktree_ops._worktree_branch_pr_merged(str(wt)) is False
