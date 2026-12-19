"""Resolution semantics for read-only ``gh`` callers: absolute install dir first, PATH last."""

from __future__ import annotations

import os
import stat

import pytest

from hermes_platform.resolver.github_cli import github_cli_command, locate_github_cli


def _make_exe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.mark.platforms("posix")
def test_absolute_install_dir_wins_over_path_shim(tmp_path, monkeypatch):
    real = _make_exe(tmp_path / "known" / "gh")
    shim = _make_exe(tmp_path / "shim" / "gh")
    monkeypatch.setenv("PATH", str(shim.parent))

    res = locate_github_cli(known_dirs=(str(real.parent),))

    assert res.kind == "known_path"
    assert res.command == (str(real),)
    assert res.source == f"known_dir:{real.parent}"
    assert github_cli_command(known_dirs=(str(real.parent),)) == str(real)


@pytest.mark.platforms("posix")
def test_no_absolute_candidate_falls_back_to_path(tmp_path, monkeypatch):
    shim = _make_exe(tmp_path / "shim" / "gh")
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(shim.parent))

    res = locate_github_cli(known_dirs=(str(empty),))

    assert res.kind == "path_executable"
    assert res.command == (str(shim),)
    assert github_cli_command(known_dirs=(str(empty),)) == str(shim)


@pytest.mark.platforms("posix")
def test_missing_everywhere_returns_default_command(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    res = locate_github_cli(known_dirs=(str(empty),))

    assert res.kind == "missing"
    assert res.command == ()
    assert github_cli_command(known_dirs=(str(empty),)) == "gh"
    assert github_cli_command(known_dirs=(str(empty),), default="fallback") == "fallback"
