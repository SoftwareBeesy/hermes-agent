"""The acceptance receipt stamps which ``gh`` login answered, and where it came from.

#KANIDENT1B: ``_gh_env`` only pins a profile-owned login for a *routed* home. A worker
completing its own card keeps the launcher's HOME, and a profile without a login of its own
falls through to the box's ``~/.config/gh/hosts.yml``. ``ok: True`` alone cannot say whether
per-profile isolation held; the receipt states the login (``gh_login``) and its provenance
(``gh_identity``: profile, ambient, no-login, unknown).
"""
import json
import os
import re
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect


@pytest.fixture
def github(tmp_path, monkeypatch):
    state = {"conclusion": "success", "head": "a" * 40, "reads": 0, "requests": [],
             "state": "OPEN", "login": "b-login",
             "required": [{"context": "required", "app": {"databaseId": 1}}],
             "merge_commit": "c" * 40}
    env_dump = tmp_path / "gh_env.json"
    user_exit4 = tmp_path / "user_exit4"
    state["env_dump"] = env_dump
    state["user_exit4"] = user_exit4

    def graphql_state(entry):
        raw = str(entry.get("state", "open")).lower()
        if entry.get("merged") or raw == "merged":
            return "MERGED"
        return "OPEN" if raw == "open" else "CLOSED"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["requests"].append(self.path)
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query).get("query", [""])[0]
            prs = state.get("prs") or {}
            sha = state["head"]
            if path == "/user":
                value = {"login": state["login"]}
            elif path == "/graphql":
                number_match = re.search(r"pullRequest\(number:(\d+)\)", query)
                entry = prs.get(int(number_match[1])) if prs and number_match else None
                if entry is not None:
                    value = {"data": {"repository": {"pullRequest": {
                        "headRefOid": entry["head"], "baseRefName": "main",
                        "state": graphql_state(entry),
                        "baseRef": {"branchProtectionRule": {
                            "requiredStatusChecks": state["required"]}}}}}}
                else:
                    value = {"data": {"repository": {"pullRequest": {
                        "headRefOid": sha, "baseRefName": "main", "state": state["state"],
                        "baseRef": {"branchProtectionRule": {"requiredStatusChecks": state["required"]}}}}}}
            elif "/rules/branches/" in path:
                value = [[]]
            elif "/check-runs" in path:
                head_match = re.search(r"/commits/([0-9a-f]{40})/check-runs", path)
                run_sha = head_match[1] if head_match else sha
                entry = next((e for e in prs.values() if e.get("head") == run_sha), None)
                if entry is not None:
                    conclusion = entry.get("conclusion", "success")
                    run = {"id": 42, "name": "required", "head_sha": run_sha,
                           "app": {"id": 1},
                           "status": "in_progress" if conclusion == "pending" else "completed",
                           "conclusion": conclusion,
                           "html_url": "https://github.com/acme/repo/actions/runs/42"}
                    runs = [run]
                    value = [{"total_count": len(runs), "check_runs": runs}]
                elif "pages" in state:
                    value = [dict(page) for page in state["pages"]]
                else:
                    run = {"id": 42, "name": "required", "head_sha": sha,
                           "app": {"id": 1},
                           "status": "in_progress" if state["conclusion"] == "pending" else "completed",
                           "conclusion": state["conclusion"],
                           "html_url": "https://github.com/acme/repo/actions/runs/42"}
                    value = [{"total_count": 1, "check_runs": [run]}]
            elif "/statuses" in path:
                value = [[]]
            elif "/pulls/" in path:
                number_match = re.search(r"/pulls/(\d+)", path)
                entry = prs.get(int(number_match[1])) if prs and number_match else None
                if entry is not None:
                    merged = bool(entry.get("merged")) or str(entry.get("state", "")).lower() == "merged"
                    closed = merged or str(entry.get("state", "")).lower() == "closed"
                    value = {"head": {"sha": entry["head"]}, "base": {"ref": "main"},
                             "state": "closed" if closed else "open", "merged": merged,
                             "merge_commit_sha": state.get("merge_commit") if merged else None}
                else:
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
    shim = tmp_path / "bin"
    shim.mkdir()
    gh = shim / "gh"
    gh.write_text(f"#!{sys.executable}\n"
                  "import json,os,pathlib,sys,urllib.parse,urllib.request\n"
                  f"pathlib.Path({str(env_dump)!r}).write_text(json.dumps(dict(os.environ)), encoding='utf-8')\n"
                  "endpoint=sys.argv[2]\n"
                  f"if endpoint=='user' and pathlib.Path({str(user_exit4)!r}).exists():\n"
                  "    sys.exit(4)\n"
                  f"url='http://127.0.0.1:{server.server_port}/'+endpoint\n"
                  "query=[a[6:] for a in sys.argv if a.startswith('query=')]\n"
                  "if query:\n"
                  "    url += '?' + urllib.parse.urlencode({'query': query[0]})\n"
                  "print(urllib.request.urlopen(url).read().decode())\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(shim) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home"))
    kb.init_db()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _receipt(conn, tid):
    return json.loads(conn.execute(
        "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance'", (tid,)).fetchone()[0])


@pytest.mark.platforms("linux")
def test_receipt_states_the_profile_login_when_the_profile_owns_one(github, tmp_path):
    assignee_home = tmp_path / "home" / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text("GH_TOKEN=b-token\n", encoding="utf-8")
    github["login"] = "b-login"

    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
        receipt = _receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["assignee"] == "b"
    assert receipt["gh_login"] == "b-login"
    assert receipt["gh_identity"] == "profile"


@pytest.mark.platforms("linux")
def test_receipt_states_the_ambient_login_when_the_profile_has_none(github, tmp_path, monkeypatch):
    # The measured case: the completing process's HERMES_HOME is the card's own profile home,
    # so _is_routed_home is False and the pin never fires; gh keeps the caller's config.
    root = tmp_path / "home"
    profile_home = root / "profiles" / "b"
    profile_home.mkdir(parents=True)
    (profile_home / ".env").write_text("", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(profile_home))
    ambient_gh = tmp_path / "box-gh"
    ambient_gh.mkdir()
    monkeypatch.setenv("GH_TOKEN", "box-token")
    monkeypatch.setenv("GH_CONFIG_DIR", str(ambient_gh))
    github["login"] = "box-login"

    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
        receipt = _receipt(conn, tid)
    assert receipt["gh_login"] == "box-login"
    assert receipt["gh_identity"] == "ambient"
    captured = json.loads(github["env_dump"].read_text(encoding="utf-8-sig"))
    assert captured.get("GH_CONFIG_DIR") != str(profile_home / "gh")


@pytest.mark.platforms("linux")
def test_identity_probe_never_changes_the_verdict(github, tmp_path):
    # Routed home (another profile), profile b has no login of its own -> the pin makes gh
    # answer exit 4 on GET /user. The contract PR is still green, so the gate must stay green.
    assignee_home = tmp_path / "home" / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text("", encoding="utf-8")
    github["user_exit4"].touch()

    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
        receipt = _receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["gh_identity"] == "no-login"
    assert receipt["gh_login"] is None


@pytest.mark.platforms("linux")
def test_receipt_carries_no_secret(github, tmp_path, monkeypatch):
    assignee_home = tmp_path / "home" / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text("GH_TOKEN=b-token\n", encoding="utf-8")
    monkeypatch.setenv("GH_TOKEN", "box-secret-token")

    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
        receipt = _receipt(conn, tid)
    assert {"gh_login", "gh_identity"} <= set(receipt)
    payload = json.dumps(receipt)
    assert "b-token" not in payload
    assert "box-secret-token" not in payload
