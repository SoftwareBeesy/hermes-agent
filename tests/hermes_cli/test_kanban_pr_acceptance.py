"""Two lifecycle invariants, using real SQLite and a local GitHub HTTP contract."""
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
             "state": "OPEN",
             "required": [{"context": "required", "app": {"databaseId": 1}}],
             "merge_commit": "c" * 40,
             "compare": {"status": "ahead", "behind_by": 0, "ahead_by": 3},
             "trees": {}, "pr_commits": [], "branch_commits": [], "runs_by_sha": {}}

    def commit_entry(commit_sha):
        return {"sha": commit_sha,
                "commit": {"tree": {"sha": state.get("trees", {}).get(commit_sha)}}}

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
            if path == "/graphql":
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
            elif path.endswith("/pulls"):
                value = state.get("open_prs", [])
            elif "/check-runs" in path:
                head_match = re.search(r"/commits/([0-9a-f]{40})/check-runs", path)
                run_sha = head_match[1] if head_match else sha
                entry = next((e for e in prs.values() if e.get("head") == run_sha), None)
                if run_sha in state.get("runs_by_sha", {}):
                    runs = [{**run, "head_sha": run_sha}
                            for run in state["runs_by_sha"][run_sha]]
                    value = [{"total_count": len(runs), "check_runs": runs}]
                elif run_sha == (state.get("base_sha") or "e" * 40):
                    base_runs = state.get("base_runs")
                    if base_runs is None:
                        value = [{"total_count": 0, "check_runs": []}]
                    else:
                        runs = [{**run, "head_sha": run_sha} for run in base_runs]
                        value = [{"total_count": len(runs), "check_runs": runs}]
                elif entry is not None:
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
                    if "runs" in state:
                        runs = [dict(run) for run in state["runs"]]
                    else:
                        run = {"id": 42, "name": "required", "head_sha": sha,
                               "app": {"id": 1}, "status": "in_progress" if state["conclusion"] == "pending" else "completed", "conclusion": state["conclusion"],
                               "html_url": "https://github.com/acme/repo/actions/runs/42"}
                        if state.get("stale"):
                            run["head_sha"] = "b" * 40
                        body = [] if state.get("missing") else [run]
                        runs = [{**run, "id": 1000 + i, "name": "optional", "conclusion": "skipped"}
                                for i in range(100)] + body
                    value = [{"total_count": len(runs), "check_runs": runs}]
                if state.get("race"):
                    state["race"]()
                if state.get("head_change"):
                    state["head"] = "b" * 40
            elif "/statuses" in path:
                value = [list(state.get("statuses") or [])]
            elif "/pulls/" in path and path.endswith("/commits"):
                number_match = re.search(r"/pulls/(\d+)/commits", path)
                pr_commits = state.get("pr_commits", {})
                shas = (pr_commits.get(int(number_match[1]), [])
                        if isinstance(pr_commits, dict) else pr_commits)
                value = [commit_entry(commit_sha) for commit_sha in shas]
            elif path.endswith("/commits"):
                branch_name = urllib.parse.parse_qs(parsed.query).get("sha", [""])[0]
                branch_commits = state.get("branch_commits", {})
                shas = (branch_commits.get(branch_name, [])
                        if isinstance(branch_commits, dict) else branch_commits)
                value = [commit_entry(commit_sha) for commit_sha in shas]
            elif re.search(r"/commits/[0-9a-f]{40}$", path):
                commit_sha = path.rsplit("/", 1)[-1]
                value = commit_entry(commit_sha)
            elif "/pulls/" in path:
                number_match = re.search(r"/pulls/(\d+)", path)
                entry = prs.get(int(number_match[1])) if prs and number_match else None
                if entry is not None:
                    merged = bool(entry.get("merged")) or str(entry.get("state", "")).lower() == "merged"
                    closed = merged or str(entry.get("state", "")).lower() == "closed"
                    value = {"head": {"sha": entry["head"]},
                             "base": {"ref": "main", "sha": state.get("base_sha") or "e" * 40},
                             "state": "closed" if closed else "open", "merged": merged,
                             "merge_commit_sha": state.get("merge_commit") if merged else None}
                else:
                    merged = state["state"] == "MERGED"
                    value = {"head": {"sha": sha},
                             "base": {"ref": "main", "sha": state.get("base_sha") or "e" * 40},
                             "state": "closed" if merged else "open", "merged": merged,
                             "merge_commit_sha": state.get("merge_commit") if merged else None}
            elif "/compare/" in path:
                pair = path.split("/compare/", 1)[1]
                start, _, end = pair.partition("...")
                pairs = state.get("compare_by_pair") or {}
                if (start, end) in pairs:
                    value = dict(pairs[(start, end)])
                elif (start == state.get("merge_commit") and end == "main"
                      and state.get("downstream_commits") is not None):
                    value = {**state["compare"],
                             "commits": [{"sha": sha}
                                         for sha in state["downstream_commits"]]}
                else:
                    value = dict(state["compare"])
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
                  "import sys,urllib.parse,urllib.request\n"
                  "endpoint=sys.argv[2]\n"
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


@pytest.mark.platforms("linux")
def test_pr_completion_requires_current_required_evidence(github):
    with connect() as conn:
        for conclusion in ("failure", "pending", "cancelled", "timed_out", "action_required", None):
            github.update(conclusion=conclusion, head="a" * 40)
            tid = kb.create_task(conn, title="Publish", completion_contract="acme/repo")
            ok = kb.complete_task(conn, tid, result="done", metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
            assert ok is False
            task = kb.get_task(conn, tid)
            assert task.status in {"running", "ready", "blocked", "review"}
            receipts = [json.loads(r[0]) for r in conn.execute(
                "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance'", (tid,))]
            assert receipts and receipts[-1]["head_sha"] == "a" * 40
            assert "retry" in receipts[-1]["recovery"]
            assert receipts[-1]["checks"][0]["id"] == 42
        for conclusion in ("success", "neutral", "skipped"):
            github.update(conclusion=conclusion, head="a" * 40)
            tid = kb.create_task(conn, title="Publish", completion_contract="acme/repo")
            ok = kb.complete_task(conn, tid, result="done", metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
            assert ok is True
            task = kb.get_task(conn, tid)
            assert task.status == "done"
            receipts = [json.loads(r[0]) for r in conn.execute(
                "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance'", (tid,))]
            assert receipts and receipts[-1]["head_sha"] == "a" * 40
            assert receipts[-1]["ok"] is True
        for fault in ("missing", "stale", "head_change"):
            github.update(conclusion="success", head="a" * 40)
            github[fault] = True
            tid = kb.create_task(conn, title=fault, completion_contract="acme/repo")
            assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
            assert kb.get_task(conn, tid).status != "done"
            github.pop(fault)
        # Omission and a sibling repository cannot downgrade the stored declaration.
        tid = kb.create_task(conn, title="publish", completion_contract="acme/repo")
        assert not kb.complete_task(conn, tid, summary="local green")
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": "https://github.com/other/repo/pull/7"})
        before = len(github["requests"])
        local = kb.create_task(conn, title="local", completion_contract="local-only")
        assert kb.complete_task(conn, local, summary="https://github.com/acme/repo/pull/7 is background context")
        assert len(github["requests"]) == before


@pytest.mark.platforms("linux")
def test_acceptance_receipts_and_terminal_write_share_run_ownership(github):
    with connect() as conn:
        for conclusion in ("success", "failure"):
            tid = kb.create_task(conn, title="race", completion_contract="acme/repo")
            owner = kb.claim_task(conn, tid)
            run_id = owner.current_run_id
            def reclaim():
                with connect() as rival:
                    assert kb.block_task(rival, tid, reason="Reassigned during acceptance")
                    assert kb.unblock_task(rival, tid)
                    github["replacement"] = kb.claim_task(rival, tid).current_run_id
            github.update(conclusion=conclusion, race=reclaim)
            assert not kb.complete_task(conn, tid, result="done", expected_run_id=run_id,
                metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
            assert kb.get_task(conn, tid).current_run_id == github["replacement"]
            assert github["replacement"] != run_id
            assert kb.get_task(conn, tid).status != "done"
            assert conn.execute("SELECT count(*) FROM task_events WHERE task_id=? AND kind='pr_acceptance'", (tid,)).fetchone()[0] == 0
            github.pop("race")


# --- #122689: acceptance must read the repo as the ASSIGNEE profile's gh login ---

@pytest.mark.platforms("posix")
def test_acceptance_runs_gh_as_the_assignee_profile(tmp_path, monkeypatch):
    """The gh child env carries the assignee's own GH credentials (its .env),
    never the ambient/launch residue, and an invisible repo is classified
    `auth` naming the repository — not a retryable `infra` failure."""
    from pathlib import Path

    launch_home = tmp_path / "home"
    launch_home.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    assignee_home = launch_home / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text("GH_TOKEN=b-token\nBWS_ACCESS_TOKEN=b-vault\n"
                                        "OP_SERVICE_ACCOUNT_TOKEN=b-op\n", encoding="utf-8")
    # Ambient residue that must NOT decide the login.
    monkeypatch.setenv("GH_TOKEN", "launch-token")
    monkeypatch.setenv("GH_CONFIG_DIR", "/nonexistent/launch/gh")

    env_dump = tmp_path / "gh_env.json"
    shim = tmp_path / "bin"
    shim.mkdir()
    gh = shim / "gh"
    gh.write_text(f"#!{sys.executable}\nimport json, os\n"
                  f"json.dump(dict(os.environ), open({str(env_dump)!r}, 'w'))\n"
                  "print(json.dumps({'data': {'repository': None}}))\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(shim) + os.pathsep + os.environ["PATH"])
    kb.init_db()
    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
        assert kb.get_task(conn, tid).status != "done"
        receipts = [json.loads(r[0]) for r in conn.execute(
            "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance'", (tid,))]
        assert receipts[-1]["classification"] == "auth"
        assert "acme/repo" in receipts[-1]["detail"]
    captured = json.loads(env_dump.read_text())
    assert captured["GH_TOKEN"] == "b-token"
    # gh never needs the profile's vault bootstrap token, even though its .env holds one.
    assert "BWS_ACCESS_TOKEN" not in captured and "OP_SERVICE_ACCOUNT_TOKEN" not in captured
    assert captured.get("GH_CONFIG_DIR") != "/nonexistent/launch/gh"
    assert "credentials" in (kb.get_task(conn, tid).last_failure_error or "")


@pytest.mark.platforms("posix")
def test_assignee_without_own_gh_login_never_falls_through_to_ambient_login(tmp_path, monkeypatch):
    """An assignee profile with no GH_TOKEN/GH_CONFIG_DIR of its own must not inherit the
    launch user's ~/.config/gh (HOME/XDG_CONFIG_HOME stay the launch process's): gh is pinned
    to a profile-owned config dir, its 'not logged in' exit is classified `auth` naming the profile."""
    launch_home = tmp_path / "home"
    launch_home.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    assignee_home = launch_home / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text("", encoding="utf-8")
    monkeypatch.setenv("GH_TOKEN", "launch-token")
    monkeypatch.setenv("GH_CONFIG_DIR", "/nonexistent/launch/gh")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "launch-xdg"))

    env_dump = tmp_path / "gh_env.json"
    shim = tmp_path / "bin"
    shim.mkdir()
    gh = shim / "gh"
    # Real gh: GH_CONFIG_DIR wins; a config dir without hosts.yml means "not logged in" (exit 4).
    gh.write_text(f"#!{sys.executable}\nimport json, os, pathlib, sys\n"
                  f"pathlib.Path({str(env_dump)!r}).write_text(json.dumps(dict(os.environ)), encoding='utf-8')\n"
                  "if 'GH_CONFIG_DIR' in os.environ and not os.path.exists(os.environ['GH_CONFIG_DIR']):\n"
                  "    sys.exit(4)\n"
                  "print(json.dumps({'data': {'repository': None}}))\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(shim) + os.pathsep + os.environ["PATH"])
    kb.init_db()
    with connect() as conn:
        tid = kb.create_task(conn, title="as-b", completion_contract="acme/repo", assignee="b")
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
        receipt = json.loads(conn.execute(
            "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance'", (tid,)).fetchone()[0])
    assert receipt["classification"] == "auth"
    assert "'b'" in receipt["detail"] and "no login" in receipt["detail"]
    captured = json.loads(env_dump.read_text(encoding="utf-8-sig"))
    assert captured["GH_CONFIG_DIR"] == str(assignee_home / "gh")
    assert "GH_TOKEN" not in captured and "GITHUB_TOKEN" not in captured


@pytest.mark.platforms("posix")
def test_gh_env_carries_only_gh_credentials_not_the_whole_profile_scope(tmp_path, monkeypatch):
    """#134669: gh needs only its own login, so the child env must not overlay the assignee
    profile's entire secret scope — provider keys and adapter secrets stay out — while the
    #122689 identity guarantees still hold (the assignee's own GH_TOKEN wins over ambient)."""
    from hermes_cli.kanban_pr_acceptance import _gh_env

    launch_home = tmp_path / "home"
    launch_home.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    assignee_home = launch_home / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text(
        "GH_TOKEN=b-token\nWEIXIN_ADAPTER_SECRET=wx-secret-xyz\nPROVIDER_API_KEY=sk-zzz-999\n",
        encoding="utf-8")
    # Ambient residue that must not decide the login.
    monkeypatch.setenv("GH_TOKEN", "launch-token")

    env = _gh_env(str(assignee_home)) or {}
    assert env["GH_TOKEN"] == "b-token"  # assignee identity preserved over ambient
    assert "WEIXIN_ADAPTER_SECRET" not in env  # non-gh profile secret stays out
    assert "PROVIDER_API_KEY" not in env  # the assignee's provider key stays out too
    # Ambient GH_CONFIG_DIR is dropped and no fail-closed pin fires (a GH_TOKEN exists),
    # so gh's config dir is simply absent from the child env.
    assert "GH_CONFIG_DIR" not in env


@pytest.mark.platforms("posix")
@pytest.mark.parametrize("token_key", ["GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"])
def test_enterprise_only_profile_still_gets_the_fail_closed_pin(tmp_path, monkeypatch, token_key):
    """Every acceptance call targets github.com, where gh ignores the enterprise token vars and
    GH_HOST. A profile holding only an enterprise login therefore has no github.com login: it
    must get the pin, not fall through to the launcher's ~/.config/gh/hosts.yml (#134669)."""
    from hermes_cli.kanban_pr_acceptance import _gh_env

    launch_home = tmp_path / "home"
    launch_home.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    assignee_home = launch_home / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text(f"GH_HOST=ghe.corp\n{token_key}=ghe-token\n", encoding="utf-8")
    monkeypatch.setenv("GH_TOKEN", "launch-token")

    env = _gh_env(str(assignee_home)) or {}
    assert env.get("GH_TOKEN") != "launch-token"
    assert token_key not in env and "GH_HOST" not in env
    assert env["GH_CONFIG_DIR"] == str(assignee_home / "gh")


@pytest.mark.platforms("posix")
def test_gh_env_drops_ambient_enterprise_login_on_loginless_profile(tmp_path, monkeypatch):
    """#134669 follow-up: the enterprise login keys are on no strip list, so an ambient
    GHE token (the launcher's) surviving into a routed profile with no gh login of its
    own would satisfy the fail-closed check and run gh as the launcher — the #122689
    identity leak for GitHub Enterprise. The trio must be dropped, and the pin must fire."""
    from hermes_cli.kanban_pr_acceptance import _gh_env

    launch_home = tmp_path / "home"
    launch_home.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    assignee_home = launch_home / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text("OPENAI_API_KEY=sk-aaa\n", encoding="utf-8")
    # Ambient enterprise login the launcher happens to carry.
    monkeypatch.setenv("GH_HOST", "ghe.corp")
    monkeypatch.setenv("GH_ENTERPRISE_TOKEN", "launch-ghe")
    monkeypatch.setenv("GITHUB_ENTERPRISE_TOKEN", "launch-ghe-2")

    env = _gh_env(str(assignee_home)) or {}
    assert "GH_HOST" not in env and "GH_ENTERPRISE_TOKEN" not in env
    assert "GITHUB_ENTERPRISE_TOKEN" not in env
    # No login of its own survived, so the fail-closed pin fires instead of a fall-through.
    assert env["GH_CONFIG_DIR"] == str(assignee_home / "gh")


@pytest.mark.platforms("posix")
def test_gh_env_keeps_the_assignee_profiles_own_proxy(tmp_path, monkeypatch):
    """A routed child loses the launcher's .env, so a proxy in the assignee's own .env must still
    reach gh or it cannot reach github.com; a proxy is not a login, so the pin still fires."""
    from hermes_cli.kanban_pr_acceptance import _gh_env

    launch_home = tmp_path / "home"
    launch_home.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    assignee_home = launch_home / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text("HTTPS_PROXY=http://corp-proxy:3128\nNO_PROXY=localhost\n",
                                        encoding="utf-8")

    env = _gh_env(str(assignee_home)) or {}
    assert env["HTTPS_PROXY"] == "http://corp-proxy:3128" and env["NO_PROXY"] == "localhost"
    assert env["GH_CONFIG_DIR"] == str(assignee_home / "gh")


@pytest.mark.platforms("posix")
def test_gh_env_empty_transport_var_in_assignee_env_clears_the_inherited_one(tmp_path, monkeypatch):
    """``NO_PROXY=`` in the assignee's .env clears a shell-wide ``NO_PROXY=*`` (else gh would bypass
    the assignee's proxy); an empty login key still is no login, so the pin fires."""
    from hermes_cli.kanban_pr_acceptance import _gh_env

    launch_home = tmp_path / "home"
    launch_home.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(launch_home))
    monkeypatch.setenv("NO_PROXY", "*")
    assignee_home = launch_home / "profiles" / "b"
    assignee_home.mkdir(parents=True)
    (assignee_home / ".env").write_text("GH_TOKEN=\nHTTPS_PROXY=http://corp-proxy:3128\nNO_PROXY=\n",
                                        encoding="utf-8")

    env = _gh_env(str(assignee_home)) or {}
    assert env["HTTPS_PROXY"] == "http://corp-proxy:3128" and env["NO_PROXY"] == ""
    assert "GH_TOKEN" not in env and env["GH_CONFIG_DIR"] == str(assignee_home / "gh")


def test_assigned_card_with_unresolvable_profile_is_auth_not_ambient(tmp_path, monkeypatch):
    """A card assigned to a profile that no longer exists must not run gh as the completing
    process's ambient login: classification `auth` naming the profile, gh never invoked."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))  # any gh spawn would fail as infra
    kb.init_db()
    with connect() as conn:
        tid = kb.create_task(conn, title="as-ghost", completion_contract="acme/repo", assignee="ghost")
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": "https://github.com/acme/repo/pull/7"})
        receipt = json.loads(conn.execute(
            "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance'", (tid,)).fetchone()[0])
    assert receipt["classification"] == "auth"
    assert "'ghost'" in receipt["detail"] and "cannot be resolved" in receipt["detail"]


# --- KANBAN-CC-REBIND: the 'OWNER/REPO' placeholder contract and its sanctioned rebind ---

PR_URL = "https://github.com/acme/repo/pull/7"


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home"))
    kb.init_db()


def _seed_legacy_placeholder(conn, *, evidence=PR_URL):
    """A row written before the placeholder guard existed: create defaults to
    local-only and the UPDATE replays what older versions persisted — the
    fixture reproduces the legacy row; the repair under test is the rebind."""
    tid = kb.create_task(conn, title="legacy placeholder card")
    conn.execute("UPDATE tasks SET completion_contract='OWNER/REPO' WHERE id = ?", (tid,))
    if evidence is not None:
        conn.execute(
            "INSERT INTO task_events (task_id, kind, payload, created_at) VALUES (?, 'pr_acceptance', ?, ?)",
            (tid, json.dumps({"pr_url": evidence}), 1700000000),
        )
    return tid


@pytest.mark.platforms("linux")
def test_placeholder_contract_is_rejected_at_creation(kanban_home):
    with connect() as conn:
        with pytest.raises(ValueError, match="OWNER/REPO"):
            kb.create_task(conn, title="placeholder card", completion_contract="OWNER/REPO")
        assert conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0


@pytest.mark.platforms("linux")
@pytest.mark.parametrize("variant", ["owner/repo", " Owner/Repo "])
def test_placeholder_contract_rejection_is_case_and_space_insensitive(kanban_home, variant):
    with connect() as conn:
        with pytest.raises(ValueError, match="OWNER/REPO"):
            kb.create_task(conn, title="placeholder card", completion_contract=variant)


@pytest.mark.platforms("linux")
def test_placeholder_contract_fails_fast_before_any_gh_spawn(github):
    with connect() as conn:
        tid = _seed_legacy_placeholder(conn, evidence=None)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = json.loads(conn.execute(
            "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance' "
            "ORDER BY id DESC LIMIT 1", (tid,)).fetchone()[0])
        assert receipt["classification"] == "missing"
        assert "hermes kanban edit" in receipt["detail"]
        assert "--completion-contract" in receipt["detail"]
        assert "--contract-reason" in receipt["detail"]
        assert github["requests"] == []  # no gh call for a placeholder contract


@pytest.mark.platforms("linux")
def test_placeholder_receipt_names_the_repair():
    # No HTTP fixture is active here: if the placeholder guard were missing, this unit
    # call would be free to spawn gh; passing at all proves it never gets that far.
    from hermes_cli.kanban_pr_acceptance import collect_acceptance

    receipt = collect_acceptance("OWNER/REPO", PR_URL, assignee=None)
    assert receipt["ok"] is False
    assert receipt["classification"] == "missing"
    assert "hermes kanban edit" in receipt["detail"]
    assert "--completion-contract" in receipt["detail"]
    assert "--contract-reason" in receipt["detail"]


@pytest.mark.platforms("linux")
def test_rebind_contract_to_the_recorded_pr_url(kanban_home):
    with connect() as conn:
        tid = _seed_legacy_placeholder(conn)
        assert kb.edit_task(conn, tid, completion_contract=PR_URL,
                            contract_reason="PR recorded by the gate")
        assert kb.get_task(conn, tid).completion_contract == PR_URL
        event = json.loads(conn.execute(
            "SELECT payload FROM task_events WHERE task_id=? AND kind='contract_rebound'",
            (tid,)).fetchone()[0])
    assert event == {"from": "OWNER/REPO", "to": PR_URL, "reason": "PR recorded by the gate",
                     "evidence_pr_url": PR_URL}


@pytest.mark.platforms("linux")
def test_rebind_contract_to_the_repo_of_recorded_evidence(kanban_home):
    with connect() as conn:
        tid = _seed_legacy_placeholder(conn)
        assert kb.edit_task(conn, tid, completion_contract="acme/repo", contract_reason="repo only")
        assert kb.get_task(conn, tid).completion_contract == "acme/repo"


@pytest.mark.platforms("linux")
def test_rebind_refuses_a_card_that_is_already_executable(kanban_home):
    with connect() as conn:
        tid = kb.create_task(conn, title="real repo", completion_contract="acme/repo")
        with pytest.raises(ValueError, match="already executable"):
            kb.edit_task(conn, tid, completion_contract=PR_URL, contract_reason="why not")
        assert kb.get_task(conn, tid).completion_contract == "acme/repo"
        assert conn.execute(
            "SELECT count(*) FROM task_events WHERE task_id=? AND kind='contract_rebound'",
            (tid,)).fetchone()[0] == 0


@pytest.mark.platforms("linux")
def test_rebind_without_evidence_is_refused(kanban_home):
    with connect() as conn:
        tid = _seed_legacy_placeholder(conn, evidence=None)
        with pytest.raises(ValueError, match="no pr_acceptance evidence"):
            kb.edit_task(conn, tid, completion_contract=PR_URL, contract_reason="why not")
        assert kb.get_task(conn, tid).completion_contract == "OWNER/REPO"


@pytest.mark.platforms("linux")
@pytest.mark.parametrize("offender", ["other/repo", "https://github.com/other/repo/pull/9"])
def test_rebind_refuses_evidence_from_a_different_repo(kanban_home, offender):
    with connect() as conn:
        tid = _seed_legacy_placeholder(conn)
        with pytest.raises(ValueError, match="does not match the recorded evidence"):
            kb.edit_task(conn, tid, completion_contract=offender, contract_reason="why not")
        assert kb.get_task(conn, tid).completion_contract == "OWNER/REPO"


@pytest.mark.platforms("linux")
def test_placeholder_card_completes_after_rebind(github):
    with connect() as conn:
        tid = _seed_legacy_placeholder(conn)
        assert kb.edit_task(conn, tid, completion_contract=PR_URL, contract_reason="PR recorded")
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        task = kb.get_task(conn, tid)
        assert task.status == "done"
        assert task.completion_contract == PR_URL
        receipt = json.loads(conn.execute(
            "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance' "
            "ORDER BY id DESC LIMIT 1", (tid,)).fetchone()[0])
    assert receipt["ok"] is True and receipt["head_sha"] == "a" * 40


# --- KANMERGED1: a merged PR in a repo without required checks is accepted on its own CI ---

def _check_run(name, run_id, *, conclusion="success", status="completed",
               head="a" * 40, app_id=1, started_at=None):
    run = {"id": run_id, "name": name, "head_sha": head, "app": {"id": app_id},
           "status": status, "conclusion": conclusion,
           "html_url": f"https://github.com/acme/repo/actions/runs/{run_id}"}
    if started_at is not None:
        run["started_at"] = started_at
    return run


def _last_receipt(conn, tid):
    return json.loads(conn.execute(
        "SELECT payload FROM task_events WHERE task_id=? AND kind='pr_acceptance' "
        "ORDER BY id DESC LIMIT 1", (tid,)).fetchone()[0])


@pytest.mark.platforms("linux")
def test_merged_pr_without_required_checks_accepts_green_head(github):
    github.update(state="MERGED", required=[], merge_commit="d" * 40, runs=[
        _check_run("build", 1), _check_run("test", 2), _check_run("lint", 3)])
    with connect() as conn:
        tid = kb.create_task(conn, title="merged", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status == "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["classification"] == "success"
    assert receipt["required"] == []
    assert receipt["required_source"] == "none"
    assert receipt["acceptance_mode"] == "merged_no_required_checks"
    assert receipt["merge_commit"] == "d" * 40
    assert {c["name"] for c in receipt["checks"]} == {"build", "test", "lint"}


@pytest.mark.platforms("linux")
def test_merged_pr_without_required_checks_refuses_any_non_success(github):
    conclusions = ["failure", "error", "cancelled", "timed_out", "action_required", "pending", None]
    runs = []
    for i, conclusion in enumerate(conclusions, start=1):
        status = "in_progress" if conclusion == "pending" else "completed"
        runs.append(_check_run(f"ctx-{i}", i, conclusion=conclusion, status=status))
    github.update(state="MERGED", required=[], runs=runs)
    with connect() as conn:
        tid = kb.create_task(conn, title="merged failing", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] != "success"
    assert {c["name"] for c in receipt["checks"]} == {
        f"ctx-{i}" for i in range(1, len(conclusions) + 1)}


@pytest.mark.platforms("linux")
def test_merged_pr_without_checks_has_no_proof(github):
    github.update(state="MERGED", required=[], runs=[])
    with connect() as conn:
        tid = kb.create_task(conn, title="merged no checks", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["classification"] == "missing"
    assert "local-only" in receipt["detail"]


@pytest.mark.platforms("linux")
def test_merged_pr_with_only_neutral_or_skipped_checks_has_no_proof(github):
    github.update(state="MERGED", required=[], runs=[
        _check_run("neutral", 1, conclusion="neutral"),
        _check_run("skipped", 2, conclusion="skipped")])
    with connect() as conn:
        tid = kb.create_task(conn, title="merged neutral", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["classification"] == "missing"
    assert {c["classification"] for c in receipt["checks"]} == {"neutral", "skipped"}


@pytest.mark.platforms("linux")
def test_open_pr_without_required_checks_is_still_refused(github):
    github.update(state="OPEN", required=[], runs=[_check_run("build", 1)])
    with connect() as conn:
        tid = kb.create_task(conn, title="open", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["classification"] == "missing"
    assert "local-only" in receipt["detail"]


@pytest.mark.platforms("linux")
def test_merged_route_still_rechecks_head_and_merge_state(github):
    cases = {
        "head_change": ("stale", [_check_run("build", 1)], True),
        "missing": ("missing", [], False),
        "stale": ("stale", [_check_run("build", 1, head="b" * 40)], False),
    }
    with connect() as conn:
        for fault, (expected, runs, head_change) in cases.items():
            github.update(state="MERGED", required=[], head="a" * 40, runs=runs)
            github.pop("head_change", None)
            if head_change:
                github["head_change"] = True
            tid = kb.create_task(conn, title=fault, completion_contract=PR_URL)
            assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
            assert kb.get_task(conn, tid).status != "done"
            assert _last_receipt(conn, tid)["classification"] == expected
        github.pop("head_change", None)


@pytest.mark.platforms("linux")
def test_gate_merges_check_run_pages(github):
    head = "a" * 40
    optional = [_check_run("optional", 1000 + i, conclusion="skipped") for i in range(100)]
    required = _check_run("required", 42, head=head, app_id=1)
    total = len(optional) + 1
    github["pages"] = [
        {"total_count": total, "check_runs": optional},
        {"total_count": total, "check_runs": [required]},
    ]
    with connect() as conn:
        tid = kb.create_task(conn, title="paged", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status == "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["classification"] == "success"
    assert receipt["ok"] is True
    assert any(c["name"] == "required" and c["id"] == 42 for c in receipt["checks"])


@pytest.mark.platforms("linux")
def test_incomplete_check_run_pagination_is_infra(github):
    head = "a" * 40
    optional = [_check_run("optional", 1000 + i, conclusion="skipped") for i in range(100)]
    required = _check_run("required", 42, head=head, app_id=1)
    declared = len(optional) + 2  # one more than the pages actually deliver
    github["pages"] = [
        {"total_count": declared, "check_runs": optional},
        {"total_count": declared, "check_runs": [required]},
    ]
    with connect() as conn:
        tid = kb.create_task(conn, title="incomplete pagination", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["classification"] == "infra"
    assert receipt["ok"] is False


# --- ACCEPTPRE: a merged head check already red at the PR base is set aside with proof ---


@pytest.mark.platforms("linux")
def test_merged_head_red_check_that_predates_the_diff_is_accepted(github):
    base = "e" * 40
    github.update(state="MERGED", required=[], base_sha=base,
                  runs=[_check_run("build", 1),
                        _check_run("Playwright + axe", 9, conclusion="failure")],
                  base_runs=[_check_run("Playwright + axe", 99, conclusion="failure", head=base)])
    with connect() as conn:
        tid = kb.create_task(conn, title="pre-existing red", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        task = kb.get_task(conn, tid)
        receipt = _last_receipt(conn, tid)
    assert task.status == "done"
    assert receipt["ok"] is True
    assert receipt["classification"] == "success"
    assert len(receipt["pre_existing"]) == 1
    excused = receipt["pre_existing"][0]
    assert excused["name"] == "Playwright + axe"
    assert excused["head_check_id"] == 9
    assert excused["base_check_id"] == 99
    assert excused["base_sha"] == base
    assert next(c for c in receipt["checks"] if c["id"] == 9)["classification"] == "pre_existing"


@pytest.mark.platforms("linux")
def test_merged_head_red_check_green_at_base_still_blocks(github):
    base = "e" * 40
    github.update(state="MERGED", required=[], base_sha=base,
                  runs=[_check_run("build", 1),
                        _check_run("Playwright + axe", 9, conclusion="failure")],
                  base_runs=[_check_run("Playwright + axe", 99, conclusion="success", head=base)])
    with connect() as conn:
        tid = kb.create_task(conn, title="green base", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    assert "pre_existing" not in receipt


@pytest.mark.platforms("linux")
def test_merged_head_red_check_with_a_different_base_verdict_still_blocks(github):
    base = "e" * 40
    github.update(state="MERGED", required=[], base_sha=base,
                  runs=[_check_run("build", 1),
                        _check_run("Playwright + axe", 9, conclusion="failure")],
                  base_runs=[_check_run("Playwright + axe", 99, conclusion="cancelled", head=base)])
    with connect() as conn:
        tid = kb.create_task(conn, title="different base verdict", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    assert "pre_existing" not in receipt


@pytest.mark.platforms("linux")
def test_pending_head_check_is_never_set_aside(github):
    base = "e" * 40
    github.update(state="MERGED", required=[], base_sha=base,
                  runs=[_check_run("build", 1),
                        _check_run("Playwright + axe", 9, status="in_progress", conclusion=None)],
                  base_runs=[_check_run("Playwright + axe", 99, conclusion="failure", head=base)])
    with connect() as conn:
        tid = kb.create_task(conn, title="pending head", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["classification"] == "pending"
    assert "pre_existing" not in receipt


@pytest.mark.platforms("linux")
def test_pending_head_check_with_a_pending_twin_at_base_still_blocks(github):
    # Violação composta: o set-aside só vale quando os dois lados têm o mesmo veredito.
    # Um gêmeo pendente na base não prova nada e não pode absolver um head pendente.
    base = "e" * 40
    github.update(state="MERGED", required=[], base_sha=base,
                  runs=[_check_run("build", 1),
                        _check_run("Playwright + axe", 9, status="in_progress", conclusion=None)],
                  base_runs=[_check_run("Playwright + axe", 99, status="in_progress",
                                        conclusion=None, head=base)])
    with connect() as conn:
        tid = kb.create_task(conn, title="pending twin at base", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "pending"
    assert "pre_existing" not in receipt
    assert next(c for c in receipt["checks"] if c["id"] == 9)["classification"] == "pending"


@pytest.mark.platforms("linux")
def test_base_sha_equal_to_head_never_excuses_the_check_with_itself(github):
    # base.sha == head.sha: a leitura da base é o próprio head. O "gêmeo" seria o mesmo
    # check-run (id 99 dos dois lados) — prova circular, recusada antes de qualquer leitura.
    head = "a" * 40
    github.update(state="MERGED", required=[], base_sha=head,
                  base_runs=[_check_run("Playwright + axe", 99, conclusion="failure", head=head)])
    with connect() as conn:
        tid = kb.create_task(conn, title="base equals head", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    assert "pre_existing" not in receipt
    assert [c["classification"] for c in receipt["checks"]] == ["failure"]


@pytest.mark.platforms("linux")
def test_open_pr_never_uses_the_pre_existing_rule(github):
    base = "e" * 40
    github.update(state="OPEN", required=[], base_sha=base,
                  runs=[_check_run("build", 1),
                        _check_run("Playwright + axe", 9, conclusion="failure")],
                  base_runs=[_check_run("Playwright + axe", 99, conclusion="failure", head=base)])
    with connect() as conn:
        tid = kb.create_task(conn, title="open red", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert "pre_existing" not in receipt


@pytest.mark.platforms("linux")
def test_blocked_receipt_names_the_check_and_never_claims_satisfaction(github):
    base = "e" * 40
    github.update(state="MERGED", required=[], base_sha=base,
                  runs=[_check_run("build", 1),
                        _check_run("Playwright + axe", 9, conclusion="failure")],
                  base_runs=[_check_run("Playwright + axe", 99, conclusion="success", head=base)])
    with connect() as conn:
        tid = kb.create_task(conn, title="blocked message", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert "Playwright + axe" in receipt["detail"]
    assert "Required checks satisfied" not in receipt["detail"]
    assert "base sha" in receipt["recovery"]


@pytest.mark.platforms("linux")
def test_green_merged_head_pays_no_extra_base_read(github):
    base = "e" * 40
    github.update(state="MERGED", required=[], base_sha=base,
                  runs=[_check_run("build", 1), _check_run("test", 2)])
    with connect() as conn:
        tid = kb.create_task(conn, title="green head", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert not any(f"/commits/{base}/check-runs" in path for path in github["requests"])


# --- KANSKIP1: required skipped/neutral checks count as passing like GitHub does ---


def _required_runs(conclusions):
    required = [{"context": f"check-{i}", "app": {"databaseId": 1}}
                for i in range(len(conclusions))]
    runs = [_check_run(f"check-{i}", i + 1, conclusion=conclusion,
                       status="in_progress" if conclusion == "pending" else "completed")
            for i, conclusion in enumerate(conclusions)]
    return required, runs


@pytest.mark.platforms("linux")
def test_required_check_skipped_does_not_block_completion(github):
    required, runs = _required_runs(["success"] * 5 + ["skipped"])
    github.update(required=required, runs=runs)
    with connect() as conn:
        tid = kb.create_task(conn, title="skipped required", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL}) is True
        assert kb.get_task(conn, tid).status == "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["classification"] == "success"
    assert any(c["classification"] == "skipped" and c["conclusion"] == "skipped"
               for c in receipt["checks"])
    assert receipt["non_blocking"] == [{"name": "check-5", "conclusion": "skipped"}]


@pytest.mark.platforms("linux")
def test_required_check_neutral_does_not_block_completion(github):
    required, runs = _required_runs(["success"] * 5 + ["neutral"])
    github.update(required=required, runs=runs)
    with connect() as conn:
        tid = kb.create_task(conn, title="neutral required", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL}) is True
        assert kb.get_task(conn, tid).status == "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["classification"] == "success"
    assert any(c["classification"] == "neutral" and c["conclusion"] == "neutral"
               for c in receipt["checks"])
    assert receipt["non_blocking"] == [{"name": "check-5", "conclusion": "neutral"}]


@pytest.mark.platforms("linux")
def test_skipped_required_check_still_blocks_on_real_failure(github):
    required, runs = _required_runs(["failure", "skipped"] + ["success"] * 4)
    github.update(required=required, runs=runs)
    with connect() as conn:
        tid = kb.create_task(conn, title="failure required", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"


@pytest.mark.platforms("linux")
def test_skipped_required_check_still_blocks_on_pending(github):
    required, runs = _required_runs(["pending", "skipped"] + ["success"] * 4)
    github.update(required=required, runs=runs)
    with connect() as conn:
        tid = kb.create_task(conn, title="pending required", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "pending"


@pytest.mark.platforms("linux")
def test_skipped_required_check_on_old_head_is_still_stale(github):
    required, runs = _required_runs(["skipped"] + ["success"] * 5)
    github.update(required=required, runs=runs, head_change=True)
    with connect() as conn:
        tid = kb.create_task(conn, title="stale skipped", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "stale"


# --- KANBORNLATER1: a required check born after a merged head is not a failure ---

GATE_REQUIRED = [{"context": "meoffice gate", "app": {"databaseId": None}}]


@pytest.mark.platforms("linux")
def test_merged_pr_with_required_check_born_later_accepts(github):
    github.update(state="MERGED", required=GATE_REQUIRED, runs=[
        _check_run("build", 1), _check_run("test", 2)])
    with connect() as conn:
        tid = kb.create_task(conn, title="born later", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status == "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["classification"] == "success"
    assert receipt["acceptance_mode"] == "merged_required_check_born_later"
    assert receipt["required_source"] == "absent_at_head"
    assert receipt["absent_required"] == ["meoffice gate"]
    assert any(c["name"] == "meoffice gate" and c["classification"] == "missing"
               for c in receipt["checks"])


@pytest.mark.platforms("linux")
def test_merged_pr_with_required_check_born_later_refuses_open_pr(github):
    github.update(state="OPEN", required=GATE_REQUIRED, runs=[
        _check_run("build", 1), _check_run("test", 2)])
    with connect() as conn:
        tid = kb.create_task(conn, title="still open", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert "acceptance_mode" not in receipt
    assert receipt["classification"] == "missing"


@pytest.mark.platforms("linux")
def test_merged_pr_with_required_check_born_later_requires_containment(github):
    github.update(state="MERGED", required=GATE_REQUIRED, runs=[
        _check_run("build", 1), _check_run("test", 2)],
        compare={"status": "diverged", "behind_by": 1, "ahead_by": 1})
    with connect() as conn:
        tid = kb.create_task(conn, title="not contained", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert "acceptance_mode" not in receipt
    assert "containment" in receipt["detail"]


@pytest.mark.platforms("linux")
def test_merged_pr_with_required_check_born_later_refuses_red_head_run(github):
    github.update(state="MERGED", required=GATE_REQUIRED, runs=[
        _check_run("build", 1), _check_run("test", 2, conclusion="failure")])
    with connect() as conn:
        tid = kb.create_task(conn, title="red head", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert "acceptance_mode" not in receipt


@pytest.mark.platforms("linux")
def test_merged_pr_with_required_check_born_later_refuses_missing_evidence(github):
    github.update(state="MERGED", required=GATE_REQUIRED, runs=[])
    with connect() as conn:
        tid = kb.create_task(conn, title="no head evidence", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert "acceptance_mode" not in receipt


# --- KANBORNLATER2: a red required commit status is not a born-later acceptance ---

RED_STATUS_REQUIRED = [
    {"context": "meoffice gate", "app": {"databaseId": None}},
    {"context": "legacy gate", "app": {"databaseId": None}},
]


@pytest.mark.platforms("linux")
def test_merged_pr_with_red_required_status_is_refused(github):
    github.update(state="MERGED", required=RED_STATUS_REQUIRED,
                  runs=[_check_run("build", 1)],
                  statuses=[{"id": 7, "context": "legacy gate", "state": "failure",
                             "target_url": "https://ci.example/legacy/7"}])
    with connect() as conn:
        tid = kb.create_task(conn, title="red status", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done", metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    assert "acceptance_mode" not in receipt
    assert "absent_required" not in receipt
    assert any(c["name"] == "meoffice gate" and c["classification"] == "missing"
               for c in receipt["checks"])
    assert any(c["name"] == "legacy gate" and c["classification"] == "failure"
               for c in receipt["checks"])


# --- KANDEADPR1 P-04: a contract stuck on a closed-without-merge PR is rebound once ---

CLOSED_PR_URL = "https://github.com/acme/repo/pull/861"
GREEN_PR_URL = "https://github.com/acme/repo/pull/850"


def _multi_pr_state(green_conclusion="success"):
    return {
        861: {"state": "closed", "merged": False, "head": "f" * 40, "conclusion": "success"},
        850: {"state": "merged", "merged": True, "head": "a" * 40, "conclusion": green_conclusion},
    }


def _rebound_events(conn, tid):
    return [json.loads(r[0]) for r in conn.execute(
        "SELECT payload FROM task_events WHERE task_id=? AND kind='contract_rebound'",
        (tid,))]


@pytest.mark.platforms("linux")
def test_closed_contract_rebinds_once_to_green_successor(github):
    from hermes_cli.kanban_pr_acceptance_store import prepare_acceptance

    github["prs"] = _multi_pr_state()
    with connect() as conn:
        tid = kb.create_task(conn, title="dead contract", completion_contract=CLOSED_PR_URL)
        acceptance = prepare_acceptance(conn, tid, None, {"published_pr": GREEN_PR_URL})
        assert acceptance is not False
        assert acceptance[1]["ok"] is True
        assert kb.get_task(conn, tid).completion_contract == GREEN_PR_URL
        events = _rebound_events(conn, tid)
        assert len(events) == 1
        assert events[0]["from"] == CLOSED_PR_URL and events[0]["to"] == GREEN_PR_URL
        assert events[0]["reason"]
        assert kb.complete_task(conn, tid, result="done", metadata={"published_pr": GREEN_PR_URL})
        task = kb.get_task(conn, tid)
        assert task.status == "done"
        assert task.completion_contract == GREEN_PR_URL
        assert len(_rebound_events(conn, tid)) == 1


@pytest.mark.platforms("linux")
def test_closed_contract_rebind_refuses_a_successor_that_is_not_green(github):
    with connect() as conn:
        for conclusion in ("pending", "failure"):
            github["prs"] = _multi_pr_state(green_conclusion=conclusion)
            tid = kb.create_task(conn, title=f"dead {conclusion}",
                                 completion_contract=CLOSED_PR_URL)
            assert not kb.complete_task(conn, tid, result="done",
                                        metadata={"published_pr": GREEN_PR_URL})
            task = kb.get_task(conn, tid)
            assert task.status != "done"
            assert task.completion_contract == CLOSED_PR_URL
            assert conclusion in (task.last_failure_error or "")
            assert _rebound_events(conn, tid) == []


@pytest.mark.platforms("linux")
def test_closed_contract_rebind_refuses_a_different_repository(github):
    from hermes_cli.kanban_pr_acceptance_store import prepare_acceptance

    other_pr = "https://github.com/other/repo/pull/9"
    github["prs"] = {861: {"state": "closed", "merged": False, "head": "f" * 40,
                           "conclusion": "success"}}
    with connect() as conn:
        tid = kb.create_task(conn, title="cross repo", completion_contract=CLOSED_PR_URL)
        acceptance = prepare_acceptance(conn, tid, None, {"published_pr": other_pr})
        assert acceptance is not False
        assert acceptance[1]["ok"] is False
        assert "different repository" in acceptance[1]["detail"]
        assert kb.get_task(conn, tid).completion_contract == CLOSED_PR_URL
        assert _rebound_events(conn, tid) == []
    assert not any("other/repo" in path for path in github["requests"])


@pytest.mark.platforms("linux")
def test_closed_contract_rebind_happens_only_once(github):
    from hermes_cli.kanban_pr_acceptance_store import prepare_acceptance

    github["prs"] = _multi_pr_state()
    with connect() as conn:
        tid = kb.create_task(conn, title="already rebound", completion_contract=CLOSED_PR_URL)
        conn.execute(
            "INSERT INTO task_events (task_id, kind, payload, created_at) VALUES (?, 'contract_rebound', ?, ?)",
            (tid, json.dumps({"from": "OWNER/REPO", "to": CLOSED_PR_URL, "reason": "earlier"}), 1700000000))
        acceptance = prepare_acceptance(conn, tid, None, {"published_pr": GREEN_PR_URL})
        assert acceptance is not False
        assert acceptance[1]["ok"] is False
        assert "contract_rebound" in acceptance[1]["detail"]
        assert kb.get_task(conn, tid).completion_contract == CLOSED_PR_URL
        assert len(_rebound_events(conn, tid)) == 1


@pytest.mark.platforms("linux")
def test_executable_contract_is_not_freely_repointed(github):
    from hermes_cli.kanban_pr_acceptance_store import prepare_acceptance

    with connect() as conn:
        for contract_state in ("open", "merged"):
            github["prs"] = _multi_pr_state()
            github["prs"][861] = {"state": contract_state,
                                  "merged": contract_state == "merged",
                                  "head": "f" * 40, "conclusion": "success"}
            tid = kb.create_task(conn, title=f"{contract_state} contract",
                                 completion_contract=CLOSED_PR_URL)
            acceptance = prepare_acceptance(conn, tid, None, {"published_pr": GREEN_PR_URL})
            assert acceptance is not False
            assert acceptance[1]["ok"] is False
            assert "not closed without merge" in acceptance[1]["detail"]
            assert kb.get_task(conn, tid).completion_contract == CLOSED_PR_URL
            assert _rebound_events(conn, tid) == []


@pytest.mark.platforms("linux")
def test_closed_pr_receipt_names_the_dead_contract_not_infra(github):
    from hermes_cli.kanban_pr_acceptance import collect_acceptance

    github["prs"] = _multi_pr_state()
    receipt = collect_acceptance(CLOSED_PR_URL, CLOSED_PR_URL, assignee=None)
    assert receipt["ok"] is False
    assert receipt["classification"] == "closed"
    assert receipt["classification"] != "infra"
    assert "closed without merge" in receipt["detail"]
    assert "published_pr" in receipt["detail"]
    assert "rebind" in receipt["recovery"]


# --- KANREBINDFAULT1: uma leitura de rebind que falha vira recibo classificado, nunca exceção ---

def _faulted_gh(monkeypatch, fault):
    """Injeta uma falha de leitura em ``gh`` só para o PR do contrato (861); o sucessor
    (850) continua medido pelo shim real do fixture."""
    import hermes_cli.kanban_pr_acceptance as acc

    real = acc.subprocess.run

    def fake(cmd, **kwargs):
        endpoint = cmd[2]
        if endpoint.startswith("repos/acme/repo/pulls/861"):
            if fault == "auth":
                raise acc.subprocess.CalledProcessError(1, cmd, output="",
                                                        stderr="gh: HTTP 403: Forbidden")
            if fault == "api":
                raise acc.subprocess.CalledProcessError(1, cmd, output="",
                                                        stderr="gh: HTTP 502: Bad Gateway")
            if fault == "empty":
                return acc.subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")
        return real(cmd, **kwargs)

    monkeypatch.setattr(acc.subprocess, "run", fake)


@pytest.mark.platforms("linux")
@pytest.mark.parametrize("fault,classification", [
    ("auth", "auth"),
    ("api", "infra"),
    ("empty", "infra"),
])
def test_rebind_fault_records_a_classified_receipt_without_raising(github, monkeypatch,
                                                                   fault, classification):
    github["prs"] = _multi_pr_state()
    _faulted_gh(monkeypatch, fault)
    with connect() as conn:
        tid = kb.create_task(conn, title=f"rebind {fault}", completion_contract=CLOSED_PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": GREEN_PR_URL})
        task = kb.get_task(conn, tid)
        receipt = _last_receipt(conn, tid)
        assert task.status != "done"
        assert task.completion_contract == CLOSED_PR_URL
        assert (task.last_failure_error or "").startswith(f"PR acceptance {classification}:")
        assert _rebound_events(conn, tid) == []
    assert receipt["classification"] == classification
    assert receipt["ok"] is False


@pytest.mark.platforms("linux")
def test_rebind_with_non_pr_published_pr_is_missing_not_typeerror(github):
    github["prs"] = _multi_pr_state()
    with connect() as conn:
        tid = kb.create_task(conn, title="rebind non-pr", completion_contract=CLOSED_PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": "acme/repo"})
        task = kb.get_task(conn, tid)
        receipt = _last_receipt(conn, tid)
        assert task.status != "done"
        assert task.completion_contract == CLOSED_PR_URL
        assert _rebound_events(conn, tid) == []
    assert receipt["classification"] == "missing"
    assert {"head_sha", "assignee", "gh_login", "gh_identity"} <= set(receipt)
    assert "published_pr" in receipt["detail"]


# --- KANREBINDGUARD1: o guard não-PR e o try do rebind, provados por mutação ---


@pytest.mark.platforms("linux")
def test_rebind_guard_refuses_non_pr_published_pr_before_any_read(github):
    """O guard só é alcançável por chamada direta: o caminho público filtra antes.

    Prova que ``published_pr`` não-PR vira recusa ``missing`` sem nenhuma leitura do PR
    no ``gh``. O recibo da recusa carimba a identidade (uma leitura ``GET /user``), mas
    nenhuma leitura toca o PR do contrato. Apagar o guard torna este teste vermelho: o
    ``TypeError`` do comparison seguinte cai no ``except`` e a classificação vira ``infra``.
    """
    from hermes_cli.kanban_pr_acceptance_store import _rebind_dead_contract, _snapshot

    github["prs"] = _multi_pr_state()
    with connect() as conn:
        tid = kb.create_task(conn, title="guard non-pr", completion_contract=CLOSED_PR_URL)
        snapshot = _snapshot(conn, tid)
        assert snapshot[2] == CLOSED_PR_URL
        kept, receipt = _rebind_dead_contract(
            conn, tid, snapshot, CLOSED_PR_URL, "acme/repo", None)
        assert kept == snapshot
        assert receipt["ok"] is False
        assert receipt["classification"] == "missing"
        assert "not a GitHub PR URL" in receipt["detail"]
        assert {"head_sha", "assignee", "gh_login", "gh_identity"} <= set(receipt)
        assert kb.get_task(conn, tid).completion_contract == CLOSED_PR_URL
        assert _rebound_events(conn, tid) == []
    assert github["requests"] == ["/user"]  # identity stamp only; the contract PR is never read


@pytest.mark.platforms("linux")
def test_rebind_write_failure_propagates_instead_of_becoming_a_github_receipt(github, monkeypatch):
    """Falha local na escrita do rebind não é recibo do GitHub: rola para trás e sobe.

    No código anterior o ``OSError`` do ``_append_event`` era engolido pelo ``try`` e
    virava recibo ``infra`` com ``complete_task`` devolvendo False — este teste é o que
    falha lá e passa aqui. O defeito mira só o evento ``contract_rebound``: ``create_task``
    e ``record_acceptance`` também anexam eventos e precisam continuar funcionando.
    """
    real_append = kb._append_event

    def broken_append(conn, task_id, kind, payload, *args, **kwargs):
        if kind == "contract_rebound":
            raise OSError("disk I/O error while appending the rebind event")
        return real_append(conn, task_id, kind, payload, *args, **kwargs)

    github["prs"] = _multi_pr_state()
    monkeypatch.setattr(kb, "_append_event", broken_append)
    with connect() as conn:
        tid = kb.create_task(conn, title="rebind write fault", completion_contract=CLOSED_PR_URL)
        with pytest.raises(OSError):
            kb.complete_task(conn, tid, result="done", metadata={"published_pr": GREEN_PR_URL})
        task = kb.get_task(conn, tid)
        assert task.status != "done"
        assert task.completion_contract == CLOSED_PR_URL
        assert task.last_failure_error is None
        assert _rebound_events(conn, tid) == []
        assert conn.execute(
            "SELECT count(*) FROM task_events WHERE task_id=? AND kind='pr_acceptance'",
            (tid,),
        ).fetchone()[0] == 0


# --- KANCANCEL1: cancelled head checks unlocked only by same-tree green proof ---

HEAD_633 = "0f429826aebc5e095a083dec9e26c5c366e865c7"
MERGE_633 = "0337ab538abe9017ecff521fa04abc98cd5bf8a5"
TREE_633 = "536f42184445ad77132b1ae539bc1a8a8049c9d4"
CAND_A = "3a7aef47345e" + "0" * 28
CAND_B = "b613d0d950cd" + "0" * 28
HEAD_627 = "3b5f55e1c8b5923711f1e6b2610dbaebcfa230be"
MERGE_627 = "17beb67387f4fe050f5d08c463a7efd90aea134e"
TREE_627 = "e403900036febedebcc546b38314fc0b3fdfab72"
OTHER_TREE = "394d8323" + "0" * 32
CANCELLED_633 = [
    "brand scan (parceiro)",
    "image ${{ matrix.app }}",
    "integration (Postgres 16 · PgBouncer transaction · Valkey)",
    "lint · typecheck · test · build",
    "Pixel gate (mockup × app)",
    "Playwright + axe",
    "Playwright reports + axe",
]
GREEN_AT_A = [
    "Playwright + axe", "Playwright reports + axe", "Pixel gate (mockup × app)",
    "lint · typecheck · test · build", "brand scan (parceiro)",
]


@pytest.mark.platforms("linux")
def test_cancelled_runs_with_same_tree_green_run_are_accepted(github):
    github.update(
        state="MERGED", required=[], head=HEAD_633, merge_commit=MERGE_633,
        compare={"status": "ahead", "behind_by": 0, "ahead_by": 3},
        trees={HEAD_633: TREE_633, CAND_A: TREE_633, CAND_B: TREE_633,
               MERGE_633: OTHER_TREE},
        pr_commits=[HEAD_633, CAND_A],
        branch_commits=[HEAD_633, CAND_B, CAND_A],
        runs=[_check_run("paths", 1, head=HEAD_633),
              _check_run("docs", 2, conclusion="skipped", head=HEAD_633),
              _check_run("notify", 3, conclusion="skipped", head=HEAD_633)] + [
            _check_run(name, 10 + i, conclusion="cancelled", head=HEAD_633)
            for i, name in enumerate(CANCELLED_633)],
        runs_by_sha={
            CAND_A: [_check_run(name, 100 + i) for i, name in enumerate(GREEN_AT_A)],
            CAND_B: [
                _check_run("integration (Postgres 16 · PgBouncer transaction · Valkey)", 200),
                _check_run("image ${{ matrix.app }}", 201, conclusion="skipped")],
        })
    with connect() as conn:
        tid = kb.create_task(conn, title="633 proven", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        assert kb.get_task(conn, tid).status == "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["classification"] == "success"
    assert receipt["acceptance_mode"] == "merged_no_required_checks_cancelled_proven"
    assert receipt["contained_commit"] == MERGE_633
    assert receipt["same_tree_commits_inspected"] == [CAND_A, CAND_B]
    proven_commits = {
        ev["name"]: ev["commit"] for ev in receipt["equivalent_green_evidence"]}
    assert set(proven_commits) == set(CANCELLED_633)
    assert {proven_commits[name] for name in GREEN_AT_A} == {CAND_A}
    assert proven_commits["integration (Postgres 16 · PgBouncer transaction · Valkey)"] == CAND_B
    assert proven_commits["image ${{ matrix.app }}"] == CAND_B
    non_blocking = {c["name"]: c for c in receipt["non_blocking"]}
    for name in CANCELLED_633:
        assert non_blocking[name]["url"]
        assert non_blocking[name]["proven_by"]["commit"] == proven_commits[name]
    assert "merged_no_required_checks_cancelled_proven" in receipt["detail"]
    assert CAND_A in receipt["detail"] and CAND_B in receipt["detail"]


@pytest.mark.platforms("linux")
def test_cancelled_runs_without_same_tree_green_run_still_block(github):
    names = [f"cancelled-{i}" for i in range(8)]
    branch_commit = "b" * 40
    github.update(
        state="MERGED", required=[], head=HEAD_627, merge_commit=MERGE_627,
        compare={"status": "ahead", "behind_by": 0, "ahead_by": 3},
        trees={HEAD_627: TREE_627, branch_commit: OTHER_TREE, MERGE_627: OTHER_TREE},
        pr_commits=[HEAD_627], branch_commits=[HEAD_627, branch_commit, MERGE_627],
        runs=[_check_run(name, 10 + i, conclusion="cancelled", head=HEAD_627)
              for i, name in enumerate(names)] + [
            _check_run(f"skipped-{i}", 30 + i, conclusion="skipped", head=HEAD_627)
            for i in range(2)],
        runs_by_sha={branch_commit: [_check_run(names[0], 100)]})
    with connect() as conn:
        tid = kb.create_task(conn, title="627 unproven", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "infra"
    assert receipt["acceptance_mode"] == "merged_no_required_checks"
    assert receipt["cancelled_without_proof"]
    assert {c["reason"] for c in receipt["cancelled_without_proof"]} == {
        "no_same_tree_green_run"}
    assert any(name in receipt["detail"] for name in names)


@pytest.mark.platforms("linux")
def test_cancelled_runs_not_contained_in_branch_still_block(github):
    github.update(
        state="MERGED", required=[], merge_commit="d" * 40,
        compare={"status": "diverged", "behind_by": 2, "ahead_by": 1},
        trees={"a" * 40: OTHER_TREE},
        runs=[_check_run("build", 1),
              _check_run("Playwright + axe", 9, conclusion="cancelled")])
    with connect() as conn:
        tid = kb.create_task(conn, title="not contained", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "infra"
    assert {c["reason"] for c in receipt["cancelled_without_proof"]} == {"not_contained"}


@pytest.mark.platforms("linux")
def test_head_failure_is_never_waived_by_the_same_tree_proof(github):
    head = "a" * 40
    candidate = "f" * 40
    github.update(
        state="MERGED", required=[], merge_commit="d" * 40,
        trees={head: TREE_633, candidate: TREE_633},
        branch_commits=[head, candidate],
        runs=[_check_run("unit", 1, conclusion="failure"),
              _check_run("Playwright + axe", 9, conclusion="cancelled")],
        runs_by_sha={candidate: [_check_run("Playwright + axe", 100)]})
    with connect() as conn:
        tid = kb.create_task(conn, title="failure wins", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    assert not any("/commits?sha=" in path for path in github["requests"])
    assert not any("/pulls/7/commits" in path for path in github["requests"])


@pytest.mark.platforms("linux")
def test_same_tree_proof_ignores_a_candidate_that_is_also_cancelled(github):
    head = "a" * 40
    candidate = "f" * 40
    github.update(
        state="MERGED", required=[], merge_commit="d" * 40,
        trees={head: TREE_633, candidate: TREE_633},
        branch_commits=[head, candidate],
        runs=[_check_run("build", 1),
              _check_run("Playwright + axe", 9, conclusion="cancelled")],
        runs_by_sha={candidate: [
            _check_run("Playwright + axe", 100, conclusion="cancelled")]})
    with connect() as conn:
        tid = kb.create_task(conn, title="candidate cancelled", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "infra"
    assert {c["reason"] for c in receipt["cancelled_without_proof"]} == {
        "no_same_tree_green_run"}


@pytest.mark.platforms("linux")
def test_skipped_on_the_same_tree_counts_as_proof(github):
    head = "a" * 40
    candidate = "f" * 40
    github.update(
        state="MERGED", required=[], merge_commit="d" * 40,
        trees={head: TREE_633, candidate: TREE_633},
        branch_commits=[head, candidate],
        runs=[_check_run("build", 1),
              _check_run("image ${{ matrix.app }}", 9, conclusion="cancelled")],
        runs_by_sha={candidate: [
            _check_run("image ${{ matrix.app }}", 100, conclusion="skipped")]})
    with connect() as conn:
        tid = kb.create_task(conn, title="skipped proves", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["acceptance_mode"] == "merged_no_required_checks_cancelled_proven"
    assert receipt["contained_commit"] == "d" * 40
    proven = next(c for c in receipt["non_blocking"]
                  if c["name"] == "image ${{ matrix.app }}")
    assert proven["proven_by"]["conclusion"] == "skipped"
    assert proven["proven_by"]["commit"] == candidate


# --- ACCEPTCURE1: vermelho do head curado por descendente verde do merge ---

CURED_HEAD = "1" * 40
CURED_MERGE = "2" * 40
CURED_CAND = "3" * 40


@pytest.mark.platforms("linux")
def test_merged_head_red_check_cured_by_a_green_descendant_is_accepted(github):
    github.update(
        state="MERGED", required=[], head=CURED_HEAD, merge_commit=CURED_MERGE,
        compare={"status": "ahead", "behind_by": 0, "ahead_by": 1},
        compare_by_pair={(CURED_MERGE, CURED_CAND): {"status": "ahead", "behind_by": 0,
                                                     "ahead_by": 1}},
        open_prs=[{"number": 141, "head": {"sha": CURED_CAND}}],
        runs=[_check_run("build", 1, head=CURED_HEAD),
              _check_run("test-summary", 9, conclusion="failure", head=CURED_HEAD)],
        runs_by_sha={CURED_CAND: [
            _check_run("test-summary", 109, head=CURED_CAND, app_id=1)]})
    with connect() as conn:
        tid = kb.create_task(conn, title="cured downstream", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        assert kb.get_task(conn, tid).status == "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["classification"] == "success"
    assert receipt["acceptance_mode"] == "merged_no_required_checks_cured_downstream"
    assert receipt["cured_downstream"][0]["cured_by_sha"] == CURED_CAND
    assert receipt["cured_downstream"][0]["source"] == "pr#141"
    assert receipt["cured_downstream_inspected"] == 1
    cured_check = next(c for c in receipt["non_blocking"] if c["name"] == "test-summary")
    assert cured_check["conclusion"] == "cured_downstream"
    assert cured_check["cured_by_sha"] == CURED_CAND


@pytest.mark.platforms("linux")
def test_merged_head_red_check_without_a_green_descendant_still_blocks(github):
    github.update(
        state="MERGED", required=[], head=CURED_HEAD, merge_commit=CURED_MERGE,
        compare={"status": "ahead", "behind_by": 0, "ahead_by": 1},
        downstream_commits=[CURED_CAND],
        compare_by_pair={(CURED_MERGE, CURED_CAND): {"status": "ahead", "behind_by": 0}},
        runs=[_check_run("build", 1, head=CURED_HEAD),
              _check_run("test-summary", 9, conclusion="failure", head=CURED_HEAD)],
        runs_by_sha={CURED_CAND: [
            _check_run("test-summary", 109, conclusion=None, status="in_progress",
                       head=CURED_CAND)]})
    with connect() as conn:
        tid = kb.create_task(conn, title="no green descendant", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    assert "cured_downstream" not in receipt
    assert "A check-run is accepted only once it completes green at the head." in receipt["detail"]


@pytest.mark.platforms("linux")
def test_downstream_green_of_a_different_check_does_not_cure_the_red(github):
    # Primeiro caso: outro ``name`` verde. Segundo: mesmo ``name`` com ``app.id`` diferente.
    candidates = [
        _check_run("other-check", 109, head=CURED_CAND, app_id=1),
        _check_run("test-summary", 109, head=CURED_CAND, app_id=2),
    ]
    with connect() as conn:
        for i, candidate_run in enumerate(candidates):
            github.update(
                state="MERGED", required=[], head=CURED_HEAD, merge_commit=CURED_MERGE,
                compare={"status": "ahead", "behind_by": 0, "ahead_by": 1},
                downstream_commits=[CURED_CAND],
                compare_by_pair={(CURED_MERGE, CURED_CAND): {"status": "ahead", "behind_by": 0}},
                runs=[_check_run("build", 1, head=CURED_HEAD),
                      _check_run("test-summary", 9, conclusion="failure", head=CURED_HEAD)],
                runs_by_sha={CURED_CAND: [candidate_run]})
            tid = kb.create_task(conn, title=f"different check {i}", completion_contract=PR_URL)
            assert not kb.complete_task(conn, tid, result="done",
                                        metadata={"published_pr": PR_URL})
            assert kb.get_task(conn, tid).status != "done"
            receipt = _last_receipt(conn, tid)
            assert receipt["ok"] is False
            assert receipt["classification"] == "failure"
            assert "cured_downstream" not in receipt


@pytest.mark.platforms("linux")
def test_downstream_skipped_run_does_not_cure_the_red(github):
    # O descendente do merge tem run do mesmo check+App, mas concluído ``skipped``.
    # Só ``success`` cura; neutral/skipped não provam nada aqui, então o vermelho do
    # head continua bloqueante.
    github.update(
        state="MERGED", required=[], head=CURED_HEAD, merge_commit=CURED_MERGE,
        compare={"status": "ahead", "behind_by": 0, "ahead_by": 1},
        downstream_commits=[CURED_CAND],
        compare_by_pair={(CURED_MERGE, CURED_CAND): {"status": "ahead", "behind_by": 0}},
        runs=[_check_run("build", 1, head=CURED_HEAD),
              _check_run("test-summary", 9, conclusion="failure", head=CURED_HEAD)],
        runs_by_sha={CURED_CAND: [
            _check_run("test-summary", 109, conclusion="skipped",
                       head=CURED_CAND, app_id=1)]})
    with connect() as conn:
        tid = kb.create_task(conn, title="skipped downstream", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    assert "cured_downstream" not in receipt


@pytest.mark.platforms("linux")
def test_downstream_green_at_a_non_descendant_commit_does_not_cure_the_red(github):
    # Run verde do mesmo check+App no head de um PR aberto, mas esse commit NÃO é
    # descendente do merge (``diverged``/``behind``): a prova exige descendência, então
    # não cura e o vermelho do head continua bloqueante.
    github.update(
        state="MERGED", required=[], head=CURED_HEAD, merge_commit=CURED_MERGE,
        compare={"status": "ahead", "behind_by": 0, "ahead_by": 1},
        compare_by_pair={(CURED_MERGE, CURED_CAND): {"status": "diverged", "behind_by": 3,
                                                     "ahead_by": 1}},
        open_prs=[{"number": 142, "head": {"sha": CURED_CAND}}],
        runs=[_check_run("build", 1, head=CURED_HEAD),
              _check_run("test-summary", 9, conclusion="failure", head=CURED_HEAD)],
        runs_by_sha={CURED_CAND: [
            _check_run("test-summary", 109, head=CURED_CAND, app_id=1)]})
    with connect() as conn:
        tid = kb.create_task(conn, title="non-descendant green", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    assert "cured_downstream" not in receipt


# --- WAIVCANCEL3: nominal waiver + proof measured at the merge commit ---

HEAD_W = "a" * 40
MERGE_W = "c" * 40


def _waiver_comment(checks, *, at="2026-12-20T00:00:00Z",
                    reason="CI was cancelled during the merge window"):
    payload = {"checks": list(checks), "reason": reason, "at": at}
    return "Nominal waiver\n```waiver\n" + json.dumps(payload) + "\n```"


def _proof_comment(sha, names, *, command="gh run view {name}",
                   measured_at="2026-12-20T00:00:00Z"):
    checks = {name: {"command": command.format(name=name), "output": "green",
                     "measured_at": measured_at, "sha": sha}
              for name in names}
    return "Equivalent proof\n```proof\n" + json.dumps(
        {"sha": sha, "checks": checks}) + "\n```"


def _merged_cancelled_state(github, *, cancelled=("deploy",), extra_runs=(),
                            merge=MERGE_W, compare=None):
    runs = [_check_run("build", 1, head=HEAD_W)]
    runs += [_check_run(name, 10 + i, conclusion="cancelled", head=HEAD_W)
             for i, name in enumerate(cancelled)]
    runs += list(extra_runs)
    github.update(
        state="MERGED", required=[], head=HEAD_W, merge_commit=merge,
        compare=compare or {"status": "ahead", "behind_by": 0, "ahead_by": 1},
        runs=runs)


@pytest.mark.platforms("linux")
def test_waived_cancelled_check_accepts_with_nominal_waiver_and_proof(github):
    _merged_cancelled_state(github)
    with connect() as conn:
        tid = kb.create_task(conn, title="waived", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator",
                       _waiver_comment(["deploy"]) + "\n" + _proof_comment(MERGE_W, ["deploy"]))
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        assert kb.get_task(conn, tid).status == "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["classification"] == "success"
    assert receipt["acceptance_mode"] == "merged_waived_cancelled_check"
    assert "waiver_refused" not in receipt
    assert "cancelled_without_proof" not in receipt
    assert receipt["waiver"]["author"] == "operator"
    waived = {c["name"]: c for c in receipt["waived_checks"]}
    assert set(waived) == {"deploy"}
    assert waived["deploy"]["conclusion"] == "cancelled"
    assert waived["deploy"]["proof"]["sha"] == MERGE_W
    assert MERGE_W in receipt["detail"]


@pytest.mark.platforms("linux")
def test_waived_cancelled_check_accepts_via_metadata_check_proof(github):
    _merged_cancelled_state(github)
    proof = {"checks": {"deploy": {"command": "gh run view deploy", "output": "green",
                                   "measured_at": "2026-12-20T00:00:00Z", "sha": MERGE_W}}}
    with connect() as conn:
        tid = kb.create_task(conn, title="metadata proof", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator", _waiver_comment(["deploy"]))
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL,
                                          "check_proof": proof}) is True
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["acceptance_mode"] == "merged_waived_cancelled_check"
    assert receipt["waived_checks"][0]["proof"]["sha"] == MERGE_W


@pytest.mark.platforms("linux")
def test_waived_author_is_ignored(github):
    from hermes_cli import kanban_pr_acceptance_store as kps

    with connect() as conn:
        tid = kb.create_task(conn, title="self waiver", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "worker",
                       _waiver_comment(["deploy"]) + "\n" + _proof_comment(MERGE_W, ["deploy"]))
        assert kps._acceptance_waiver(conn, tid, "worker", {}) is None
        other = kps._acceptance_waiver(conn, tid, "operator", {})
    assert other is not None
    assert other["author"] == "worker"
    assert set(other["checks"]) == {"deploy"}
    assert other["checks"]["deploy"]["proof"]["sha"] == MERGE_W


@pytest.mark.platforms("linux")
def test_waived_cancelled_check_without_waiver_stays_infra(github):
    _merged_cancelled_state(github)
    with connect() as conn:
        tid = kb.create_task(conn, title="no waiver", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "infra"
    assert receipt["acceptance_mode"] == "merged_no_required_checks"
    assert "waiver_refused" not in receipt
    assert receipt["cancelled_without_proof"]


@pytest.mark.platforms("linux")
def test_waived_never_covers_a_real_failure(github):
    _merged_cancelled_state(github, extra_runs=[_check_run("unit", 50, conclusion="failure",
                                                           head=HEAD_W)])
    with connect() as conn:
        tid = kb.create_task(conn, title="failure wins", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator",
                       _waiver_comment(["deploy"]) + "\n" + _proof_comment(MERGE_W, ["deploy"]))
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    assert "failure" in receipt["waiver_refused"]


@pytest.mark.platforms("linux")
def test_waiver_requires_every_cancelled_check_named(github):
    _merged_cancelled_state(github, cancelled=("deploy", "migrate"))
    with connect() as conn:
        tid = kb.create_task(conn, title="partial waiver", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator",
                       _waiver_comment(["deploy"]) + "\n" + _proof_comment(MERGE_W, ["deploy"]))
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert "migrate" in receipt["waiver_refused"]


@pytest.mark.platforms("linux")
def test_waiver_naming_a_check_not_cancelled_is_refused(github):
    _merged_cancelled_state(github)
    with connect() as conn:
        tid = kb.create_task(conn, title="extra name", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator",
                       _waiver_comment(["deploy", "ghost"])
                       + "\n" + _proof_comment(MERGE_W, ["deploy", "ghost"]))
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert "ghost" in receipt["waiver_refused"]


@pytest.mark.platforms("linux")
def test_waived_proof_sha_must_be_the_merge_commit(github):
    _merged_cancelled_state(github)
    with connect() as conn:
        tid = kb.create_task(conn, title="wrong sha", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator",
                       _waiver_comment(["deploy"])
                       + "\n" + _proof_comment("d" * 40, ["deploy"]))
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert "no equivalent proof measured at the merge commit for deploy" == receipt["waiver_refused"]


@pytest.mark.platforms("linux")
def test_waived_proof_needs_output_and_date(github):
    _merged_cancelled_state(github)
    incomplete = {"sha": MERGE_W, "checks": {"deploy": {
        "command": "gh run view deploy", "measured_at": "2026-12-20T00:00:00Z"}}}
    with connect() as conn:
        tid = kb.create_task(conn, title="incomplete proof", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator", _waiver_comment(["deploy"]))
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL,
                                              "check_proof": incomplete})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert "no equivalent proof measured at the merge commit for deploy" == receipt["waiver_refused"]


@pytest.mark.platforms("linux")
def test_waived_merge_not_contained_is_refused(github):
    _merged_cancelled_state(github,
                            compare={"status": "diverged", "behind_by": 2, "ahead_by": 1})
    with connect() as conn:
        tid = kb.create_task(conn, title="diverged", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator",
                       _waiver_comment(["deploy"]) + "\n" + _proof_comment(MERGE_W, ["deploy"]))
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert "behind_by=2" in receipt["waiver_refused"]


@pytest.mark.platforms("linux")
def test_cancelled_proven_precedence_beats_a_waiver(github):
    candidate = "f" * 40
    github.update(
        state="MERGED", required=[], head=HEAD_W, merge_commit=MERGE_W,
        compare={"status": "ahead", "behind_by": 0, "ahead_by": 1},
        trees={HEAD_W: TREE_633, candidate: TREE_633},
        pr_commits=[HEAD_W, candidate], branch_commits=[HEAD_W, candidate],
        runs=[_check_run("build", 1, head=HEAD_W),
              _check_run("deploy", 9, conclusion="cancelled", head=HEAD_W)],
        runs_by_sha={candidate: [_check_run("deploy", 100)]})
    with connect() as conn:
        tid = kb.create_task(conn, title="precedence", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator",
                       _waiver_comment(["deploy"]) + "\n" + _proof_comment("d" * 40, ["deploy"]))
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["acceptance_mode"] == "merged_no_required_checks_cancelled_proven"
    assert "waived_checks" not in receipt
    assert "waiver_refused" not in receipt


@pytest.mark.platforms("linux")
def test_waived_with_nothing_blocking_is_ignored(github):
    github.update(state="MERGED", required=[], head=HEAD_W, merge_commit=MERGE_W,
                  runs=[_check_run("build", 1, head=HEAD_W)])
    with connect() as conn:
        tid = kb.create_task(conn, title="all green", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator", _waiver_comment(["deploy"]))
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["acceptance_mode"] == "merged_no_required_checks"
    assert "waived_checks" not in receipt
    assert "waiver_refused" not in receipt


@pytest.mark.platforms("linux")
def test_waiver_is_never_applied_when_required_checks_exist(github):
    github.update(state="MERGED", required=[{"context": "required", "app": {"databaseId": 1}}],
                  head=HEAD_W, merge_commit=MERGE_W,
                  runs=[_check_run("required", 42, conclusion="cancelled", head=HEAD_W)])
    with connect() as conn:
        tid = kb.create_task(conn, title="required mode", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator",
                       _waiver_comment(["required"]) + "\n" + _proof_comment(MERGE_W, ["required"]))
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt.get("acceptance_mode") != "merged_waived_cancelled_check"
    assert "waived_checks" not in receipt


@pytest.mark.platforms("linux")
def test_waived_detail_survives_a_skipped_sibling(github):
    _merged_cancelled_state(
        github, extra_runs=[_check_run("docs", 60, conclusion="skipped", head=HEAD_W)])
    with connect() as conn:
        tid = kb.create_task(conn, title="skipped sibling", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator",
                       _waiver_comment(["deploy"]) + "\n" + _proof_comment(MERGE_W, ["deploy"]))
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["acceptance_mode"] == "merged_waived_cancelled_check"
    assert MERGE_W in receipt["detail"]
    assert "skipped/neutral" not in receipt["detail"]


@pytest.mark.platforms("linux")
def test_malformed_waived_block_is_ignored(github):
    _merged_cancelled_state(github)
    with connect() as conn:
        tid = kb.create_task(conn, title="malformed", completion_contract=PR_URL)
        kb.add_comment(conn, tid, "operator", "waiver:\n```waiver\n{not json}\n```")
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "infra"
    assert receipt["acceptance_mode"] == "merged_no_required_checks"
    assert "waiver_refused" not in receipt


# --- PGSUP1: required acceptance grades the newest entry of each context, not a superseded one ---

PGSUP1_REQUIRED = [{"context": "required", "app": {"databaseId": 1}}]


def _required_entries(receipt):
    return [c for c in receipt["checks"] if c["name"] == "required"]


@pytest.mark.platforms("linux")
def test_required_check_superseded_cancelled_does_not_block_completion(github):
    github.update(state="MERGED", required=PGSUP1_REQUIRED, merge_commit="d" * 40, runs=[
        _check_run("required", 160954784375, conclusion="cancelled",
                   started_at="2026-12-27T04:12:13Z"),
        _check_run("required", 160969404255, conclusion="success",
                   started_at="2026-12-27T04:56:40Z")])
    with connect() as conn:
        tid = kb.create_task(conn, title="superseded cancelled", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        assert kb.get_task(conn, tid).status == "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["classification"] == "success"
    entries = _required_entries(receipt)
    assert len(entries) == 1
    assert entries[0]["id"] == 160969404255
    assert entries[0]["conclusion"] == "success"
    assert entries[0]["superseded_ids"] == [160954784375]


@pytest.mark.platforms("linux")
def test_required_check_latest_cancelled_still_blocks_completion(github):
    github.update(state="MERGED", required=PGSUP1_REQUIRED, merge_commit="d" * 40, runs=[
        _check_run("required", 160954784375, conclusion="success",
                   started_at="2026-12-27T04:12:13Z"),
        _check_run("required", 160969404255, conclusion="cancelled",
                   started_at="2026-12-27T04:56:40Z")])
    with connect() as conn:
        tid = kb.create_task(conn, title="latest cancelled", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "infra"
    entries = _required_entries(receipt)
    assert len(entries) == 1
    assert entries[0]["id"] == 160969404255
    assert entries[0]["conclusion"] == "cancelled"
    assert entries[0]["superseded_ids"] == [160954784375]


@pytest.mark.platforms("linux")
def test_required_check_latest_failure_still_blocks_completion(github):
    github.update(state="MERGED", required=PGSUP1_REQUIRED, merge_commit="d" * 40, runs=[
        _check_run("required", 160954784375, conclusion="success",
                   started_at="2026-12-27T04:12:13Z"),
        _check_run("required", 160969404255, conclusion="failure",
                   started_at="2026-12-27T04:56:40Z")])
    with connect() as conn:
        tid = kb.create_task(conn, title="latest failure", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    entries = _required_entries(receipt)
    assert len(entries) == 1
    assert entries[0]["id"] == 160969404255
    assert entries[0]["conclusion"] == "failure"
    assert entries[0]["superseded_ids"] == [160954784375]


@pytest.mark.platforms("linux")
def test_required_check_other_app_failure_still_blocks_completion(github):
    """A green in one app must never supersede another app's red for a required context.

    Required context with no fixed app: app 1 is cancelled (101) then success (102),
    app 2 fails (200). Deduping per context alone would drop 200 as "superseded" and
    let app 1's green accept completion; the gate must keep both newest-per-app
    entries and block on app 2's failure.
    """
    github.update(state="MERGED", required=GATE_REQUIRED, merge_commit="d" * 40, runs=[
        _check_run("meoffice gate", 101, conclusion="cancelled",
                   started_at="2026-12-27T04:12:13Z", app_id=1),
        _check_run("meoffice gate", 102, conclusion="success",
                   started_at="2026-12-27T04:56:40Z", app_id=1),
        _check_run("meoffice gate", 200, conclusion="failure",
                   started_at="2026-12-27T04:30:00Z", app_id=2)])
    with connect() as conn:
        tid = kb.create_task(conn, title="other app failure", completion_contract=PR_URL)
        assert not kb.complete_task(conn, tid, result="done",
                                    metadata={"published_pr": PR_URL})
        assert kb.get_task(conn, tid).status != "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is False
    assert receipt["classification"] == "failure"
    entries = [c for c in receipt["checks"] if c["name"] == "meoffice gate"]
    by_id = {c["id"]: c for c in entries}
    assert set(by_id) == {102, 200}
    assert by_id[102]["superseded_ids"] == [101]
    assert "superseded_ids" not in by_id[200]
    for entry in entries:
        assert 200 not in entry.get("superseded_ids", [])


@pytest.mark.platforms("linux")
def test_required_check_three_entries_picks_the_last_attempt(github):
    github.update(state="MERGED", required=PGSUP1_REQUIRED, merge_commit="d" * 40, runs=[
        _check_run("required", 160954784375, conclusion="cancelled",
                   started_at="2026-12-27T04:12:13Z"),
        _check_run("required", 160960000000, conclusion="failure",
                   started_at="2026-12-27T04:30:00Z"),
        _check_run("required", 160969404255, conclusion="success",
                   started_at="2026-12-27T04:56:40Z")])
    with connect() as conn:
        tid = kb.create_task(conn, title="three entries", completion_contract=PR_URL)
        assert kb.complete_task(conn, tid, result="done",
                                metadata={"published_pr": PR_URL}) is True
        assert kb.get_task(conn, tid).status == "done"
        receipt = _last_receipt(conn, tid)
    assert receipt["ok"] is True
    assert receipt["classification"] == "success"
    entries = _required_entries(receipt)
    assert len(entries) == 1
    assert entries[0]["id"] == 160969404255
    assert entries[0]["conclusion"] == "success"
    assert entries[0]["superseded_ids"] == [160954784375, 160960000000]
