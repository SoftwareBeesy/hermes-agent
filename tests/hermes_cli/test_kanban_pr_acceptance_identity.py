"""KANIDENT1: the acceptance receipt stamps which ``gh`` login answered.

``_gh_env`` pins the login only for a *routed* home; a worker completing its own card keeps the
launcher's HOME and falls through to ``~/.config/gh/hosts.yml``. The receipt now records
``gh_login``/``gh_identity`` so ``ok: True`` never implies a per-profile isolation that may not
exist.
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect

PR_URL = "https://github.com/acme/repo/pull/7"


@pytest.fixture
def github_contract(tmp_path, monkeypatch):
    """Loopback GitHub contract plus a gh shim; the shim exits 4 on ``GET /user`` when the
    ``user_exit`` flag file exists, so a pinned profile can be told it has no login."""
    state = {"conclusion": "success", "head": "a" * 40, "reads": 0, "requests": [],
             "state": "OPEN", "login": "b-login", "merge_commit": "c" * 40,
             "required": [{"context": "required", "app": {"databaseId": 1}}]}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["requests"].append(self.path)
            sha = state["head"]
            if self.path == "/user":
                value = {"login": state["login"]}
            elif self.path == "/graphql":
                value = {"data": {"repository": {"pullRequest": {
                    "headRefOid": sha, "baseRefName": "main", "state": state["state"],
                    "baseRef": {"branchProtectionRule": {"requiredStatusChecks": state["required"]}}}}}}
            elif "/rules/branches/" in self.path:
                value = [[]]
            elif "/check-runs" in self.path:
                run = {"id": 42, "name": "required", "head_sha": sha, "app": {"id": 1},
                       "status": "completed", "conclusion": state["conclusion"],
                       "html_url": "https://github.com/acme/repo/actions/runs/42"}
                value = [{"total_count": 1, "check_runs": [run]}]
            elif "/statuses" in self.path:
                value = [[]]
            elif "/pulls/" in self.path:
                merged = state["state"] == "MERGED"
                value = {"head": {"sha": sha}, "base": {"ref": "main"},
                         "state": "closed" if merged else "open", "merged": merged,
                         "merge_commit_sha": state.get("merge_commit") if merged else None}
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(value).encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    env_dump = tmp_path / "gh_env.json"
    user_exit = tmp_path / "user_exit"
    shim = tmp_path / "bin"
    shim.mkdir()
    gh = shim / "gh"
    gh.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, urllib.request\n"
        "endpoint = sys.argv[2] if len(sys.argv) > 2 else ''\n"
        f"json.dump(dict(os.environ), open({str(env_dump)!r}, 'w'))\n"
        f"if endpoint == 'user' and os.path.exists({str(user_exit)!r}):\n"
        "    sys.stderr.write('gh has no login\\n')\n"
        "    sys.exit(4)\n"
        f"u = 'http://127.0.0.1:{server.server_port}/' + endpoint\n"
        "print(urllib.request.urlopen(u).read().decode())\n",
        encoding="utf-8")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(shim) + os.pathsep + os.environ["PATH"])
    state["env_dump"] = env_dump
    state["user_exit"] = user_exit
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _last_receipt(conn, tid):
    return json.loads(conn.execute(
        "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance' "
        "ORDER BY id DESC LIMIT 1", (tid,)).fetchone()[0])


def _profile(tmp_path, name):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    profile = home / "profiles" / name
    profile.mkdir(parents=True)
    return home, profile


@pytest.mark.platforms("posix")
def test_receipt_states_the_profile_login_when_the_profile_owns_one(tmp_path, monkeypatch, github_contract):
    home, profile = _profile(tmp_path, "b")
    (profile / ".env").write_text("GH_TOKEN=b-token\n", encoding="utf-8")
    # A card owned by another profile: the login is pinned to that profile's own secret.
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("GH_TOKEN", "box-ambient-token")
    kb.init_db()
    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["assignee"] == "b"
    assert receipt["gh_login"] == "b-login"
    assert receipt["gh_identity"] == "profile"


@pytest.mark.platforms("posix")
def test_receipt_states_the_ambient_login_when_the_profile_has_none(tmp_path, monkeypatch, github_contract):
    _home, profile = _profile(tmp_path, "b")
    (profile / ".env").write_text("", encoding="utf-8")
    # The card is the caller's own (routed is False): gh keeps the launcher's config and reads
    # the box's login instead of a profile-owned one.
    monkeypatch.setenv("HERMES_HOME", str(profile))
    monkeypatch.setenv("GH_TOKEN", "box-ambient-token")
    monkeypatch.setenv("GH_CONFIG_DIR", str(tmp_path / "box-gh"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "box-xdg"))
    github_contract["login"] = "box-login"
    kb.init_db()
    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["gh_login"] == "box-login"
    assert receipt["gh_identity"] == "ambient"
    captured = json.loads(github_contract["env_dump"].read_text(encoding="utf-8-sig"))
    # The pin did not fire: gh kept the launcher's config dir, not a profile-owned one.
    assert captured.get("GH_CONFIG_DIR") != str(profile / "gh")


@pytest.mark.platforms("posix")
def test_identity_probe_never_changes_the_verdict(tmp_path, monkeypatch, github_contract):
    home, profile = _profile(tmp_path, "b")
    (profile / ".env").write_text("", encoding="utf-8")
    # Another profile completes the card (routed is True); with no login of its own gh is pinned
    # to an empty config dir and answers "no login" (exit 4) on the identity probe.
    monkeypatch.setenv("HERMES_HOME", str(home))
    github_contract["user_exit"].write_text("", encoding="utf-8")
    kb.init_db()
    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["gh_identity"] == "no-login"
    assert receipt["gh_login"] is None


@pytest.mark.platforms("posix")
def test_receipt_carries_no_secret(tmp_path, monkeypatch, github_contract):
    home, profile = _profile(tmp_path, "b")
    (profile / ".env").write_text("GH_TOKEN=b-token\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("GH_TOKEN", "box-ambient-token")
    kb.init_db()
    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    # The stamp records the identity it observed, yet never the token that proves it.
    assert receipt["gh_login"] == "b-login" and receipt["gh_identity"] == "profile"
    text = json.dumps(receipt)
    assert "b-token" not in text
    assert "box-ambient-token" not in text
