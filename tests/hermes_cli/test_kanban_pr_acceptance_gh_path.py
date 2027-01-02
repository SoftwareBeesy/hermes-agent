"""The kanban acceptance read must run the locator's absolute ``gh``, not the PATH shim."""

from __future__ import annotations

import subprocess

import pytest

from hermes_cli import kanban_pr_acceptance as acceptance


def _write_gh(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 2\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def _capture_api(monkeypatch):
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return subprocess.CompletedProcess(command, 0, stdout="{}", stderr="")

    monkeypatch.setattr(acceptance.subprocess, "run", fake_run)
    return captured


@pytest.mark.platforms("posix")
def test_api_runs_the_absolute_gh_the_locator_resolves(tmp_path, monkeypatch):
    real = _write_gh(tmp_path / "known" / "gh")
    shim = _write_gh(tmp_path / "shim" / "gh")
    monkeypatch.setattr(acceptance, "_gh_candidate_dirs", lambda: (str(real.parent),))
    monkeypatch.setenv("PATH", str(shim.parent))
    captured = _capture_api(monkeypatch)

    acceptance._api("repos/acme/repo")

    assert captured["command"][0] == str(real)
    assert captured["command"][0] != str(shim)


@pytest.mark.platforms("posix")
def test_api_falls_back_to_literal_gh_when_the_locator_is_empty(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(acceptance, "_gh_candidate_dirs", lambda: (str(empty),))
    monkeypatch.setenv("PATH", str(empty))
    captured = _capture_api(monkeypatch)

    acceptance._api("repos/acme/repo")

    assert captured["command"][0] == "gh"
