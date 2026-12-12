"""Contrato de spawn do worker do Kanban: o cwd nunca entra no ``sys.path``.

O worker nasce com ``cwd=workspace`` (as file tools dependem disso) e roda via ``-m``. Sem
``-P`` o CPython põe o cwd em ``sys.path[0]``; quando o workspace é um worktree do próprio
``hermes-agent``, o ``hermes_bootstrap.py`` do worktree sombreia o do install e o worker morre
em ``NoCommittedEnvironment`` (WKSAFEPATH).
"""

from __future__ import annotations

import subprocess
import sys

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_dispatch as kbd


def _task() -> kb.Task:
    return kb.Task(
        id="t_safepath",
        title="safepath",
        body=None,
        assignee="coder",
        status="running",
        priority=0,
        created_by="test",
        created_at=1,
        started_at=None,
        completed_at=None,
        workspace_kind="worktree",
        workspace_path=None,
        claim_lock=None,
        claim_expires=None,
        tenant=None,
        branch_name=None,
    )


def test_worker_argv_puts_safepath_before_module_flag() -> None:
    """``-P`` fica imediatamente antes de ``-m`` no argv do worker."""
    argv = kbd._worker_argv(_task(), "coder", None)
    assert "-m" in argv
    module_index = argv.index("-m")
    assert argv[module_index - 1] == "-P"
    assert argv[module_index + 1] == "hermes_cli.kanban_worker_client"


def test_worker_argv_ignores_shadow_bootstrap_in_cwd(tmp_path) -> None:
    """Com ``-P``, um ``hermes_bootstrap.py`` no cwd não é importado (o do install vence)."""
    (tmp_path / "hermes_bootstrap.py").write_text(
        "raise RuntimeError('shadow bootstrap do cwd foi importado')\n",
        encoding="utf-8",
    )

    argv = kbd._worker_argv(_task(), "coder", None)
    proc = subprocess.run(
        [*argv[:2], "-c", "import hermes_bootstrap"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    combined = proc.stdout + proc.stderr
    assert "RuntimeError" not in combined
    assert "shadow bootstrap do cwd foi importado" not in combined
