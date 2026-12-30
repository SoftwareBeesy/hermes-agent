"""Real shell/CLI ingress: inherited context is not a board-write grant."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

from hermes_cli import kanban_db as kb
from hermes_cli.kanban_db_connect import connect
from tools import kanban_tools
from tools.environments.local import LocalEnvironment


ROOT = Path(__file__).resolve().parents[2]


def _worker_board(tmp_path, monkeypatch):
    db = tmp_path / "assigned.db"
    conn = connect(db)
    own, foreign = [kb.create_task(conn, title=title) for title in ("own", "foreign")]
    for tid in (own, foreign):
        kb.claim_task(conn, tid)
    task = kb.get_task(conn, own)
    for key, value in {
        "HERMES_KANBAN_DB": str(db), "HERMES_KANBAN_BOARD": "default",
        "HERMES_KANBAN_TASK": own, "HERMES_KANBAN_RUN_ID": str(task.current_run_id),
        "HERMES_KANBAN_CLAIM_LOCK": task.claim_lock, "HOME": str(tmp_path),
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("HERMES_DELEGATED_CHILD_CONTEXT", raising=False)
    return conn, own, foreign


def _scope_script(tmp_path, own, foreign, *, tools):
    script = tmp_path / "descendant.py"
    body = (
        "import os, sys, json\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from tools import kanban_tools as kt\n"
        "from agent.delegation_context import is_dispatcher_owned_worker_context\n"
        f"own, foreign = {own!r}, {foreign!r}\n"
        "out = {'marker': os.environ.get('HERMES_DELEGATED_CHILD_CONTEXT'),"
        " 'owner': is_dispatcher_owned_worker_context(), 'default': kt._default_task_id(None),"
        " 'db': os.getenv('HERMES_KANBAN_DB'), 'board': os.getenv('HERMES_KANBAN_BOARD')}\n"
        "out['show'] = json.loads(kt._handle_show({'task_id':own}))\n"
    )
    if tools:
        body += (
            "out['tools'] = [json.loads(kt._handle_complete({'task_id': t, 'summary':'must refuse'}))"
            " for t in (own,foreign)]\n"
        )
    script.write_text(body + "print('SCOPE_RESULT=' + json.dumps(out))\n")
    return script


def _scope_row(output):
    return json.loads(next(line.split("SCOPE_RESULT=", 1)[1]
                           for line in output.splitlines() if "SCOPE_RESULT=" in line))


def _cli(terminal, *args):
    command = (f"cd {shlex.quote(str(ROOT))} && {shlex.quote(sys.executable)} "
               f"-m hermes_cli.main kanban " + " ".join(shlex.quote(a) for a in args))
    return terminal.execute(command)


def test_worker_shell_settles_a_foreign_card_through_the_cli(tmp_path, monkeypatch):
    """The dispatched worker owns its run: its shell carries board/location pins but no
    descendant marker, so the CLI can settle a foreign card while the tool path stays
    scoped to the worker's own task."""
    conn, own, foreign = _worker_board(tmp_path, monkeypatch)
    script = _scope_script(tmp_path, own, foreign, tools=False)
    terminal = LocalEnvironment(cwd=str(tmp_path))
    try:
        result = terminal.execute(f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}")
        row = _scope_row(result.get("output", ""))
        assert row["marker"] is None, row
        assert row["show"]["task"]["id"] == own, row
        assert row["owner"] is True and row["default"] is None, row
        assert row["db"] == str(tmp_path / "assigned.db") and row["board"] == "default"
        complete = _cli(terminal, "complete", foreign, "--result", "settled-by-worker")
        assert complete["returncode"] == 0, complete["output"]
        comment = _cli(terminal, "comment", own, "probe")
        assert comment["returncode"] == 0, comment["output"]
    finally:
        terminal.cleanup()
    assert kb.get_task(conn, foreign).status == "done"
    assert "completed" in [event.kind for event in kb.list_events(conn, foreign)]
    assert "commented" in [event.kind for event in kb.list_events(conn, own)]
    assert json.loads(kanban_tools._handle_complete({"summary": "parent handoff"}))["ok"]
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()


def test_worker_shell_settles_a_card_on_another_board(tmp_path, monkeypatch):
    """A worker shell resolves an explicit ``--board`` (no DB pin) and settles a card on a
    board that is not its own."""
    home = tmp_path / "kanban-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_KANBAN_HOME", str(home))
    for key in ("HERMES_KANBAN_DB", "HERMES_KANBAN_BOARD", "HERMES_KANBAN_TASK",
                "HERMES_KANBAN_RUN_ID", "HERMES_KANBAN_CLAIM_LOCK",
                "HERMES_DELEGATED_CHILD_CONTEXT"):
        monkeypatch.delenv(key, raising=False)

    def run_cli(*arguments):
        return subprocess.run(
            [sys.executable, "-m", "hermes_cli.main", "kanban", *arguments],
            cwd=ROOT, env=dict(os.environ), stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=45, check=False,
        )

    created = run_cli("--board", "default", "create", "fixture")
    assert created.returncode == 0, (created.stdout, created.stderr)
    tid = next(word for word in created.stdout.split() if word.startswith("t_"))
    blocked = run_cli("--board", "default", "block", tid, "fixture awaiting")
    assert blocked.returncode == 0, (blocked.stdout, blocked.stderr)

    monkeypatch.setenv("HERMES_KANBAN_TASK", "t_worker_scope")
    monkeypatch.setenv("HERMES_KANBAN_RUN_ID", "1")
    monkeypatch.setenv("HERMES_KANBAN_CLAIM_LOCK", "lock")
    terminal = LocalEnvironment(cwd=str(tmp_path))
    try:
        unblock = _cli(terminal, "--board", "default", "unblock", tid)
        assert unblock["returncode"] == 0, unblock["output"]
        comment = _cli(terminal, "--board", "default", "comment", tid, "probe")
        assert comment["returncode"] == 0, comment["output"]
    finally:
        terminal.cleanup()
    conn = connect(home / "kanban.db")
    try:
        assert kb.get_task(conn, tid).status in ("ready", "todo")
        kinds = [event.kind for event in kb.list_events(conn, tid)]
        assert "unblocked" in kinds and "commented" in kinds, kinds
    finally:
        conn.close()


def test_delegate_child_shell_stays_fenced(tmp_path, monkeypatch):
    """A real ``delegate_task`` child inherits the marker and cannot settle either card
    through the shell, CLI or tool."""
    from agent.delegation_context import delegated_child_context

    conn, own, foreign = _worker_board(tmp_path, monkeypatch)
    assert kb.block_task(conn, foreign, reason="fixture awaiting orchestrator")
    script = _scope_script(tmp_path, own, foreign, tools=True)
    with delegated_child_context("child-repro"):
        terminal = LocalEnvironment(cwd=str(tmp_path))
        try:
            result = terminal.execute(f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}")
            row = _scope_row(result.get("output", ""))
            assert row["marker"] and row["marker"] != "1", row
            assert all("error" in value for value in row["tools"]), row
            complete = _cli(terminal, "complete", foreign, "--result", "must refuse")
            assert complete["returncode"] != 0, complete["output"]
            assert "delegate_task child contexts cannot mutate Kanban tasks" in complete["output"]
            unblock = _cli(terminal, "unblock", foreign)
            assert unblock["returncode"] != 0, unblock["output"]
            assert "delegate_task child contexts cannot mutate Kanban tasks" in unblock["output"]
        finally:
            terminal.cleanup()
    assert kb.get_task(conn, own).status == "running"
    assert kb.get_task(conn, foreign).status == "blocked"
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()


def test_task_shell_does_not_inherit_the_workers_kanban_source(tmp_path, monkeypatch):
    """``hermes chat -q`` in a task shell would send ``kanban``, a label only the gateway mints."""
    from agent.session_source import session_source_for
    from gateway import session_context as sc

    _worker_board(tmp_path, monkeypatch)
    monkeypatch.setattr(sc, "_session_context_engaged", False)
    sc.reset_session_vars()
    monkeypatch.setenv("HERMES_SESSION_SOURCE", "kanban")
    terminal = LocalEnvironment(cwd=str(tmp_path))
    try:
        result = terminal.execute('echo "source=${HERMES_SESSION_SOURCE-unset}"')
    finally:
        terminal.cleanup()
    assert "source=unset" in result["output"], result
    assert session_source_for("cli") == "kanban"


def test_worker_cli_cannot_use_foreign_task_to_drop_run_scope(tmp_path, monkeypatch):
    conn, own, foreign = _worker_board(tmp_path, monkeypatch)
    assert "error" in json.loads(kanban_tools._handle_complete({"task_id": foreign, "summary": "no"}))
    proc = subprocess.run(
        [sys.executable, "-m", "hermes_cli.main", "kanban", "complete", foreign, "--result", "no"],
        cwd=ROOT, env=dict(os.environ), stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=45,
        check=False,
    )
    assert proc.returncode != 0 and "worker is scoped to task" in proc.stderr, (proc.stdout, proc.stderr)
    assert kb.get_task(conn, foreign).status == "running"
    attachment = tmp_path / "note.txt"
    attachment.write_text("fixture")
    assert kb.block_task(conn, foreign, reason="fixture awaiting orchestrator")
    for arguments in (["attach", foreign, str(attachment)], ["unblock", foreign]):
        proc = subprocess.run([sys.executable, "-m", "hermes_cli.main", "kanban", *arguments],
                              cwd=ROOT, env=dict(os.environ), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=45, check=False)
        assert proc.returncode != 0, (arguments, proc.stdout, proc.stderr)
    assert not kb.list_attachments(conn, foreign)
    assert json.loads(kanban_tools._handle_complete({"task_id": own, "summary": "parent"}))["ok"]
    conn.close()


def test_child_shell_can_write_a_kanban_board_outside_its_lineage_root(tmp_path, monkeypatch):
    """The fence a delegate_task child inherits applies to ITS lineage's board, not to every Kanban
    DB its shell touches: a repro run against a scratch HERMES_HOME got a silently read-only board
    (``connect`` opened ``?mode=ro``; ``write_txn`` raised PermissionError). Real ``terminal``
    ingress, real subprocess, real SQLite — the lineage board stays fenced in the same shell."""
    from agent.delegation_context import delegated_child_context

    lineage_home = tmp_path / "lineage"
    scratch_home = tmp_path / "scratch"
    for home in (lineage_home, scratch_home):
        home.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_HOME", str(lineage_home))
    monkeypatch.delenv("HERMES_DELEGATED_CHILD_CONTEXT", raising=False)
    for key in ("HERMES_KANBAN_DB", "HERMES_KANBAN_BOARD", "HERMES_KANBAN_TASK", "HERMES_KANBAN_HOME"):
        monkeypatch.delenv(key, raising=False)
    connect(kb.kanban_db_path()).close()  # the owner initializes the lineage board
    script = tmp_path / "repro.py"
    script.write_text(
        "import os, sys, json\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from hermes_cli import kanban_db as kb\n"
        "from hermes_cli.kanban_db_connect import connect\n"
        "out = {'marker': os.environ.get('HERMES_DELEGATED_CHILD_CONTEXT')}\n"
        "try:\n"
        "    conn = connect(kb.kanban_db_path()); kb.create_task(conn, title='lineage'); out['lineage'] = 'WROTE'\n"
        "except PermissionError as exc:\n"
        "    out['lineage'] = 'fenced: ' + str(exc)\n"
        f"os.environ['HERMES_HOME'] = {str(scratch_home)!r}\n"
        "import hermes_constants; hermes_constants._default_hermes_root_memo = None\n"
        "conn = connect(kb.kanban_db_path()); out['scratch'] = kb.create_task(conn, title='scratch')\n"
        "print('SCOPE_RESULT=' + json.dumps(out))\n"
    )
    with delegated_child_context("child-repro"):
        terminal = LocalEnvironment(cwd=str(tmp_path))
        try:
            result = terminal.execute(f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}")
        finally:
            terminal.cleanup()
    output = result.get("output", "")
    row = json.loads(next(line.split("SCOPE_RESULT=", 1)[1] for line in output.splitlines() if "SCOPE_RESULT=" in line))
    assert row["marker"] and row["marker"] != "1", row
    assert row["lineage"].startswith("fenced"), row
    assert row["scratch"], row
    scratch_conn = connect(scratch_home / "kanban.db")
    assert kb.get_task(scratch_conn, row["scratch"]).title == "scratch"
    scratch_conn.close()
