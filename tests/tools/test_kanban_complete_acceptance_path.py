"""KANACCEPT1/KANACCEPT2: the acceptance gate runs the real ``gh`` and classifies why it failed.

Regression for the worker session whose ``PATH`` put a bot ``gh`` wrapper first: the
wrapper refuses with exit 2 (no HTTP call at all) and the gate called it a retryable
``infra`` failure. KANACCEPT2 also resolves the real binary by absolute install path
(``_gh_candidate_dirs``), so a wrapper first on ``PATH`` is never consulted, and it tells
a transport failure (DNS/connect, ``infra``) apart from a wrapper/identity refusal
(``auth``). These tests drive the real ``kanban_complete`` tool handler with hermetic
shims — no network, no real ``gh``, no real ``kanban.db``.
"""
from __future__ import annotations

import json
import logging
import os
import sys

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc

HEAD = "a" * 40
PR_URL = "https://github.com/acme/repo/pull/7"
CONTRACT = "acme/repo"

_FAKE_GH = '''#!__PYTHON__
import json, os, sys

mode = os.environ.get("FAKE_GH_MODE", "green")
endpoint = sys.argv[2] if len(sys.argv) > 2 else ""

if mode == "no-login":
    sys.stderr.write("gh: not logged in\\n")
    sys.exit(4)
if mode == "transport":
    sys.stderr.write("dial tcp: lookup api.github.com on 127.0.0.53:53: no such host\\n")
    sys.exit(1)
if mode == "tls":
    sys.stderr.write("x509: certificate signed by unknown authority\\n")
    sys.exit(1)
if mode == "http-500":
    sys.stderr.write("HTTP 502: Bad Gateway (https://api.github.com/graphql)\\n")
    sys.exit(1)
if mode == "http-403":
    sys.stderr.write("HTTP 403: Forbidden (https://api.github.com/graphql)\\n")
    sys.exit(1)
if mode == "refuse" or not os.environ.get("GH_TOKEN"):
    sys.stderr.write("gh (wrapper de bot): recusado - GH_TOKEN vazio.\\n")
    sys.exit(2)

head = "__HEAD__"
conclusion = os.environ.get("FAKE_GH_CONCLUSION", "success")
if endpoint == "user":
    print(json.dumps({"login": "fake-login"}))
elif endpoint == "graphql":
    print(json.dumps({"data": {"repository": {"pullRequest": {
        "headRefOid": head, "baseRefName": "main", "state": "OPEN",
        "baseRef": {"branchProtectionRule": {"requiredStatusChecks": [
            {"context": "required", "app": {"databaseId": 1}}]}}}}}}))
elif "/rules/branches/" in endpoint:
    print(json.dumps([[]]))
elif "/check-runs" in endpoint:
    runs = [] if os.environ.get("FAKE_GH_MISSING") else [{
        "id": 42, "name": "required", "head_sha": head, "app": {"id": 1},
        "status": "completed", "conclusion": conclusion,
        "html_url": "https://github.com/acme/repo/actions/runs/42"}]
    print(json.dumps([{"total_count": len(runs), "check_runs": runs}]))
elif "/statuses" in endpoint:
    print(json.dumps([[]]))
elif "/pulls/" in endpoint:
    print(json.dumps({"head": {"sha": head}, "base": {"ref": "main"},
                      "state": "open", "merged": False, "merge_commit_sha": None}))
else:
    sys.stderr.write("unexpected endpoint: " + endpoint + "\\n")
    sys.exit(1)
'''


def _install_gh(directory):
    directory.mkdir()
    gh = directory / "gh"
    gh.write_text(
        _FAKE_GH.replace("__PYTHON__", sys.executable).replace("__HEAD__", HEAD),
        encoding="utf-8")
    gh.chmod(0o755)
    return gh


@pytest.fixture
def worker(tmp_path, monkeypatch):
    """A worker session: isolated home, claimed card assigned to a resolvable profile,
    plus a ``wrapper`` dir (the bot gh) and a ``cli`` dir (the green gh).

    ``_gh_candidate_dirs`` defaults to ``()`` here so PATH-based tests stay on their
    shims; the absolute-resolution tests opt in with their own monkeypatch.
    """
    from pathlib import Path

    from hermes_cli import kanban_pr_acceptance as kpa

    monkeypatch.setattr(kpa, "_gh_candidate_dirs", lambda: ())
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_PROFILE", "test-worker")
    monkeypatch.delenv("HERMES_SESSION_ID", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    profile = home / "profiles" / "test-worker"
    profile.mkdir(parents=True)
    (profile / "config.yaml").write_text("model: test\n", encoding="utf-8")

    wrapper = _install_gh(tmp_path / "wrapper")
    cli = _install_gh(tmp_path / "cli")

    kb._INITIALIZED_PATHS.clear()
    kb.init_db()
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title="acceptance", assignee="test-worker",
                             completion_contract=CONTRACT)
        kb.claim_task(conn, tid)
        run_id = kb._current_run_id(conn, tid)
    monkeypatch.setenv("HERMES_KANBAN_TASK", tid)
    monkeypatch.setenv("HERMES_KANBAN_RUN_ID", str(run_id))

    return {"tid": tid, "profile": profile, "wrapper": wrapper, "cli": cli}


def _receipt(tid):
    with kbc.connect() as conn:
        row = conn.execute(
            "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance'",
            (tid,)).fetchone()
    return json.loads(row[0]) if row else None


def _complete(summary="done"):
    from tools import kanban_tools as kt

    return json.loads(kt._handle_complete({
        "summary": summary,
        "metadata": {"published_pr": PR_URL},
    }))


@pytest.mark.platforms("linux")
def test_refused_wrapper_is_auth_naming_the_binary_without_stderr(worker, monkeypatch, caplog):
    monkeypatch.setenv("PATH", os.pathsep.join(
        [str(worker["wrapper"].parent), str(worker["cli"].parent), os.environ["PATH"]]))
    monkeypatch.setenv("FAKE_GH_MODE", "refuse")

    with caplog.at_level(logging.WARNING, logger="hermes_cli.kanban_pr_acceptance"):
        out = _complete()

    assert "error" in out
    assert "PR acceptance auth:" in out["error"]
    assert str(worker["wrapper"]) in out["error"]
    assert "retry" not in out["error"].lower()

    receipt = _receipt(worker["tid"])
    assert receipt["classification"] == "auth"
    assert receipt["ok"] is False
    assert receipt["gh_path"] == str(worker["wrapper"])
    assert "GH_TOKEN vazio" not in json.dumps(receipt)

    records = [r for r in caplog.records if r.name == "hermes_cli.kanban_pr_acceptance"]
    assert len(records) == 1
    message = records[0].getMessage()
    assert "CalledProcessError" in message
    assert "returncode=2" in message
    assert "graphql" in message


@pytest.mark.platforms("linux")
def test_green_shim_without_a_profile_token_is_auth_not_success(worker, monkeypatch):
    monkeypatch.setenv("PATH", os.pathsep.join(
        [str(worker["wrapper"].parent), str(worker["cli"].parent), os.environ["PATH"]]))
    monkeypatch.setenv("FAKE_GH_MODE", "green")

    out = _complete()

    assert "error" in out
    assert "PR acceptance auth:" in out["error"]
    receipt = _receipt(worker["tid"])
    assert receipt["classification"] == "auth"
    assert receipt["ok"] is False


@pytest.mark.platforms("linux")
def test_green_read_with_the_profile_token_completes_without_the_wrapper(worker, monkeypatch):
    (worker["profile"] / ".env").write_text("GH_TOKEN=profile-token\n", encoding="utf-8")
    monkeypatch.setenv("PATH", os.pathsep.join(
        [str(worker["cli"].parent), os.environ["PATH"]]))
    monkeypatch.setenv("FAKE_GH_MODE", "green")

    out = _complete()

    assert out.get("ok") is True, out
    receipt = _receipt(worker["tid"])
    assert receipt["classification"] == "success"
    assert receipt["ok"] is True
    assert receipt["head_sha"] == HEAD
    assert receipt["gh_path"] == str(worker["cli"])


@pytest.mark.platforms("linux")
@pytest.mark.parametrize("env,classification", [
    ({"FAKE_GH_CONCLUSION": "failure"}, "failure"),
    ({"FAKE_GH_MISSING": "1"}, "missing"),
])
def test_red_or_missing_required_check_is_still_refused(worker, monkeypatch, env, classification):
    (worker["profile"] / ".env").write_text("GH_TOKEN=profile-token\n", encoding="utf-8")
    monkeypatch.setenv("PATH", os.pathsep.join(
        [str(worker["cli"].parent), os.environ["PATH"]]))
    monkeypatch.setenv("FAKE_GH_MODE", "green")
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    out = _complete()

    assert "error" in out
    receipt = _receipt(worker["tid"])
    assert receipt["ok"] is False
    assert receipt["classification"] == classification


def _install_refusing_wrapper(worker):
    """Turn the PATH wrapper into one that always refuses, whatever the env says."""
    worker["wrapper"].write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "sys.stderr.write('gh (wrapper de bot): recusado - GH_TOKEN vazio.\\n')\n"
        "sys.exit(2)\n",
        encoding="utf-8")
    worker["wrapper"].chmod(0o755)


@pytest.mark.platforms("linux")
def test_absolute_real_gh_wins_over_a_refusing_wrapper_first_on_path(worker, monkeypatch):
    from hermes_cli import kanban_pr_acceptance as kpa

    (worker["profile"] / ".env").write_text("GH_TOKEN=profile-token\n", encoding="utf-8")
    _install_refusing_wrapper(worker)
    monkeypatch.setattr(
        kpa, "_gh_candidate_dirs", lambda: (str(worker["cli"].parent),))
    monkeypatch.setenv("PATH", os.pathsep.join(
        [str(worker["wrapper"].parent), os.environ["PATH"]]))
    monkeypatch.setenv("FAKE_GH_MODE", "green")

    out = _complete()

    assert out.get("ok") is True, out
    receipt = _receipt(worker["tid"])
    assert receipt["classification"] == "success"
    assert receipt["ok"] is True
    assert receipt["gh_path"] == str(worker["cli"])


@pytest.mark.platforms("linux")
@pytest.mark.parametrize("mode,classification", [
    ("transport", "infra"),
    ("tls", "infra"),
    ("http-500", "infra"),
    ("http-403", "auth"),
])
def test_failure_classification_comes_from_ghs_reason(worker, monkeypatch, mode, classification):
    (worker["profile"] / ".env").write_text("GH_TOKEN=profile-token\n", encoding="utf-8")
    monkeypatch.setenv("PATH", os.pathsep.join(
        [str(worker["cli"].parent), os.environ["PATH"]]))
    monkeypatch.setenv("FAKE_GH_MODE", mode)

    out = _complete()

    assert "error" in out
    assert f"PR acceptance {classification}:" in out["error"]
    receipt = _receipt(worker["tid"])
    assert receipt["classification"] == classification
    assert receipt["ok"] is False
    serialized = json.dumps(receipt)
    assert "no such host" not in serialized
    assert "HTTP 502" not in serialized
