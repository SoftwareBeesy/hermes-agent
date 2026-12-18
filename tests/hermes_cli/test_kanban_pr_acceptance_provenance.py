"""The acceptance receipt's provenance label never takes the gate down.

#KANPROV1 (M4c): ``_gh_login_identity`` wrapped only its ``_api("user")`` probe in a
best-effort net; the provenance read (``build_profile_secret_scope``) sat outside it. A
``RuntimeError``/``ImportError`` there escaped ``collect_acceptance`` (its tuple lacked those
classes) and then ``complete_task`` (no ``try``), so a broken secret scope turned the card's
close into a traceback instead of a classified receipt. The provenance now degrades to
``"unknown"`` — never ``"ambient"``, which would assert an unmeasured origin — and the two
exception tuples also classify stray ``RuntimeError``/``ImportError`` as ``infra``.
"""
import inspect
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


@pytest.fixture(autouse=True)
def _path_shim_only(monkeypatch):
    """These tests install a ``gh`` shim on PATH; never let absolute resolution run a system gh."""
    from hermes_cli import kanban_pr_acceptance as kpa

    monkeypatch.setattr(kpa, "_gh_candidate_dirs", lambda: ())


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


def _last_receipt(conn, tid):
    return json.loads(conn.execute(
        "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance' "
        "ORDER BY created_at DESC, rowid DESC LIMIT 1", (tid,)).fetchone()[0])


def _rebound_events(conn, tid):
    return [json.loads(r[0]) for r in conn.execute(
        "SELECT payload FROM task_events WHERE task_id=? AND kind='contract_rebound'", (tid,))]


def _provenance_scope_boom(real_scope):
    """A secret scope whose *provenance* read fails, as in the M4c bench.

    ``_gh_env`` also builds the scope to pin the profile's own login; that read is left
    working so ``gh`` still answers the login. Only the call made from
    ``_gh_login_identity`` (the label) raises ``RuntimeError`` — the exact hole M4c measured.
    """
    def boom(hermes_home, **kwargs):
        if inspect.currentframe().f_back.f_code.co_name == "_gh_login_identity":
            raise RuntimeError("secret scope unavailable (M4c)")
        return real_scope(hermes_home, **kwargs)
    return boom


@pytest.mark.platforms("linux")
def test_provenance_read_failure_never_escapes_complete_task(github, tmp_path, monkeypatch):
    import agent.secret_scope as secret_scope

    assignee_home = tmp_path / "home" / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text("GH_TOKEN=b-token\n", encoding="utf-8")
    github["login"] = "b-login"
    monkeypatch.setattr(secret_scope, "build_profile_secret_scope",
                        _provenance_scope_boom(secret_scope.build_profile_secret_scope))

    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": "https://github.com/acme/repo/pull/7"}) is True
        receipt = _receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["gh_identity"] == "unknown"
    assert receipt["gh_login"] == "b-login"
    assert receipt["assignee"] == "b"


@pytest.mark.platforms("linux")
def test_runtime_error_in_acceptance_read_is_a_classified_receipt(github, monkeypatch):
    from hermes_cli import kanban_pr_acceptance as acceptance

    real_api = acceptance._api

    def fake(endpoint, **kwargs):
        if endpoint == "graphql":
            raise RuntimeError("boom")
        return real_api(endpoint, **kwargs)

    monkeypatch.setattr(acceptance, "_api", fake)

    with connect() as conn:
        tid = kb.create_task(conn, title="graphql boom", completion_contract="acme/repo")
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": "https://github.com/acme/repo/pull/7"}) is False
        task = kb.get_task(conn, tid)
        receipt = _last_receipt(conn, tid)
    assert task.status != "done"
    assert (task.last_failure_error or "").startswith("PR acceptance infra:")
    assert receipt["classification"] == "infra"
    assert receipt["ok"] is False


@pytest.mark.platforms("linux")
def test_provenance_read_failure_never_escapes_the_rebind_path(github, tmp_path):
    from hermes_cli import kanban_pr_acceptance_store as store

    closed_pr = "https://github.com/acme/repo/pull/861"
    green_pr = "https://github.com/acme/repo/pull/850"
    assignee_home = tmp_path / "home" / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text("GH_TOKEN=b-token\n", encoding="utf-8")
    github["login"] = "b-login"
    github["prs"] = {
        861: {"state": "closed", "merged": False, "head": "f" * 40, "conclusion": "success"},
        850: {"state": "merged", "merged": True, "head": "a" * 40, "conclusion": "success"},
    }

    # (a) the provenance read fails inside the candidate acceptance: the rebind still lands.
    import agent.secret_scope as secret_scope
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(secret_scope, "build_profile_secret_scope",
                   _provenance_scope_boom(secret_scope.build_profile_secret_scope))
        with connect() as conn:
            tid = kb.create_task(conn, title="dead contract", completion_contract=closed_pr,
                                 assignee="b")
            assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": green_pr}) is True
            assert kb.get_task(conn, tid).completion_contract == green_pr
            assert len(_rebound_events(conn, tid)) == 1
            assert _receipt(conn, tid)["gh_identity"] == "unknown"

    # (b) a stray RuntimeError while reading the PR state is a classified infra refusal:
    # the card stays open and the contract is untouched, never a traceback.
    def boom(*args, **kwargs):
        raise RuntimeError("pr state unavailable (M4c)")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(store, "pr_state", boom)
        with connect() as conn:
            tid = kb.create_task(conn, title="pr state boom", completion_contract=closed_pr,
                                 assignee="b")
            assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": green_pr}) is False
            task = kb.get_task(conn, tid)
            receipt = _last_receipt(conn, tid)
            assert task.status != "done"
            assert task.completion_contract == closed_pr
            assert _rebound_events(conn, tid) == []
    assert (task.last_failure_error or "").startswith("PR acceptance infra:")
    assert receipt["classification"] == "infra"
    assert receipt["ok"] is False
