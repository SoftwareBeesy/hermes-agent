"""O worker do Kanban não pode importar do cwd do card um módulo com nome da stdlib (KSHADOW1).

Um run anterior deixou ``inspect.py`` no workspace; sem ``-P`` o cwd entra em ``sys.path[0]`` e o
primeiro import do runtime (``traceback`` → ``inspect``) pega o script do card. O prune do próprio
cliente remove o cwd antes de qualquer import do runtime, e o dispatcher avisa no card quando o
workspace sombreia um módulo da stdlib.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from hermes_cli import kanban_worker_preflight as preflight

_ROUTE = str(Path(__file__).resolve().parents[2])
_CLIENT_SEED = "raise RuntimeError('shadow inspect importado do cwd')\n"


def _spawn_env() -> dict[str, str]:
    env = dict(os.environ)
    for var in ("HERMES_KANBAN_TASK", "HERMES_KANBAN_BOARD", "HERMES_KANBAN_CLAIM_LOCK",
                "HERMES_KANBAN_RUN_ID", "HERMES_KANBAN_DB", "PYTHONSAFEPATH"):
        env.pop(var, None)
    env["PYTHONPATH"] = _ROUTE
    return env


def test_worker_import_drops_cwd_from_sys_path(tmp_path) -> None:
    """O prune remove ``""``, ``"."`` e o cwd, preservando os caminhos de instalação.

    O worker real roda como ``-m`` (``__main__``), onde o prune é automático;
    ``test_worker_survives_stdlib_shadow_in_cwd`` cobre esse caminho. Aqui a
    unidade é chamada diretamente, já que um import comum não deve mexer no
    ``sys.path`` do processo que importa.
    """
    cwd = tmp_path.resolve()
    probe = (
        "import json, os, sys\n"
        "before = list(sys.path)\n"
        "from hermes_cli.kanban_worker_client import _drop_cwd_from_sys_path\n"
        "_drop_cwd_from_sys_path()\n"
        "print(json.dumps({'cwd': os.getcwd(), 'before': before, 'after': list(sys.path)}))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe], cwd=cwd, env=_spawn_env(), capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    after = payload["after"]
    assert "" not in after and "." not in after
    real_cwd = os.path.realpath(payload["cwd"])
    assert all(os.path.realpath(entry) != real_cwd for entry in after if entry)
    survivors = [entry for entry in payload["before"]
                 if entry not in ("", ".") and os.path.realpath(entry) != real_cwd]
    assert survivors and all(entry in after for entry in survivors)
    assert _ROUTE in after


def test_worker_survives_stdlib_shadow_in_cwd(tmp_path) -> None:
    """O caso do card: ``inspect.py`` que levanta no cwd não pode matar o worker no boot."""
    (tmp_path / "inspect.py").write_text(_CLIENT_SEED, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "hermes_cli.kanban_worker_client"],
        cwd=tmp_path, env=_spawn_env(), capture_output=True, text=True, check=False,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 1, combined
    assert "Kanban owner refused" in combined
    assert "shadow inspect" not in combined
    assert "source-update completion failed" not in combined


def test_shadowed_stdlib_modules_scans_workspace_root(tmp_path) -> None:
    workspace = tmp_path / "workspace"
    (workspace / "json").mkdir(parents=True)
    (workspace / "json" / "__init__.py").write_text("", encoding="utf-8")
    (workspace / "inspect.py").write_text("", encoding="utf-8")
    (workspace / "inspect2.py").write_text("", encoding="utf-8")
    (workspace / "notas.md").write_text("", encoding="utf-8")
    (workspace / "__pycache__").mkdir()

    assert preflight.shadowed_stdlib_modules(str(workspace)) == ["inspect", "json"]
    assert preflight.shadowed_stdlib_modules(str(tmp_path / "missing")) == []


@pytest.fixture
def board(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for var in ("HERMES_KANBAN_DB", "HERMES_KANBAN_HOME", "HERMES_KANBAN_WORKSPACES_ROOT",
                "HERMES_KANBAN_BOARD"):
        monkeypatch.delenv(var, raising=False)
    from hermes_cli import kanban_db as kb
    kb.init_db()
    from hermes_cli.kanban_db_connect import connect_closing
    with connect_closing() as conn:
        task_id = kb.create_task(conn, title="shadow", body="b", assignee="coder", workspace_kind="dir")
    return task_id


def test_warn_shadowed_workspace_comments_once(tmp_path, board) -> None:
    from hermes_cli import kanban_db as kb
    from hermes_cli.kanban_db_connect import connect_closing

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "inspect.py").write_text("", encoding="utf-8")
    with connect_closing() as conn:
        task = kb.get_task(conn, board)
        preflight.warn_shadowed_workspace(task, str(workspace), None)
        preflight.warn_shadowed_workspace(task, str(workspace), None)
        comments = kb.list_comments(conn, board)

    assert len(comments) == 1
    assert comments[0].author == "dispatcher"
    first_line = comments[0].body.splitlines()[0]
    assert first_line.startswith("<!-- shadow-stdlib: ")
    assert "inspect.py" in comments[0].body
    assert "renomear" in comments[0].body