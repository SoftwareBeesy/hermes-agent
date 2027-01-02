"""Persist acceptance with the same ownership snapshot as the terminal write."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from hermes_cli.kanban_db_connect import write_txn
from hermes_cli.kanban_pr_acceptance import _PR, collect_acceptance

_WAIVER_BLOCK = re.compile(r"```waiver[ \t]*\n(.*?)```", re.S)
_PROOF_BLOCK = re.compile(r"```proof[ \t]*\n(.*?)```", re.S)
_SHA_RE = re.compile(r"[0-9a-fA-F]{40}")


def _snapshot(conn, task_id):
    row = conn.execute("SELECT current_run_id, status, completion_contract FROM tasks WHERE id=?", (task_id,)).fetchone()
    return tuple(row) if row else None


def _utc_iso(created_at) -> str | None:
    try:
        return datetime.fromtimestamp(int(created_at), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _acceptance_waiver(conn, task_id, assignee, metadata) -> dict | None:
    """Dispensa nominal + prova equivalente que o registro do card oferece ao portão.

    Fonte: os comentários da task (``task_comments`` na mesma conn) e
    ``metadata['check_proof']`` (com precedência sobre os blocos ``proof``). O autor de
    cada dispensa vem do banco, nunca do JSON: comentário cujo autor é o próprio
    assignee do card é auto-dispensa e é ignorado (o worker não dispensa o próprio
    card). Limite: uma dispensa só cobre os checks que nomeia; o portão não re-mede a
    prova — exige comando, saída, data e o sha do merge commit e grava tudo no recibo.
    Bloco malformado (JSON inválido, tipo errado, chave faltando) é ignorado — esta
    função nunca levanta por isso; erro de SQLite propaga (falha local não vira recibo).
    """
    rows = conn.execute(
        "SELECT body, author, created_at FROM task_comments WHERE task_id = ? ORDER BY id",
        (task_id,)).fetchall()
    owner = (assignee or "").strip().lower()

    proofs: dict[str, dict] = {}

    def merge_proofs(block):
        if not isinstance(block, dict):
            return
        block_sha = block.get("sha")
        block_checks = block.get("checks")
        if not isinstance(block_checks, dict):
            return
        for name, raw in block_checks.items():
            if not isinstance(name, str) or not name.strip() or not isinstance(raw, dict):
                continue
            command, output, measured_at = raw.get("command"), raw.get("output"), raw.get("measured_at")
            sha = raw.get("sha") or block_sha
            if not all(isinstance(v, str) and v.strip() for v in (command, output, measured_at)):
                continue
            if not isinstance(sha, str) or not _SHA_RE.fullmatch(sha):
                continue
            proofs[name] = {"command": command, "output": output,
                            "measured_at": measured_at, "sha": sha}

    per_check: dict[str, dict] = {}
    latest: dict | None = None
    for row in rows:
        body = row["body"] or ""
        author = (row["author"] or "").strip()
        for match in _PROOF_BLOCK.finditer(body):
            try:
                merge_proofs(json.loads(match.group(1)))
            except (ValueError, TypeError):
                continue
        if not author or author.lower() == owner:
            continue
        for match in _WAIVER_BLOCK.finditer(body):
            try:
                block = json.loads(match.group(1))
            except (ValueError, TypeError):
                continue
            if not isinstance(block, dict):
                continue
            named, reason = block.get("checks"), block.get("reason")
            if (not isinstance(named, list) or not named
                    or not all(isinstance(n, str) and n.strip() for n in named)
                    or not isinstance(reason, str) or not reason.strip()):
                continue
            at = block.get("at")
            if not (isinstance(at, str) and at.strip()):
                at = _utc_iso(row["created_at"])
            entry = {"author": author, "at": at, "reason": reason.strip()}
            for name in named:
                per_check[name] = entry
            latest = entry

    if not per_check or latest is None:
        return None

    if isinstance(metadata, dict):
        merge_proofs(metadata.get("check_proof"))

    checks = {name: {**entry, "proof": proofs.get(name)}
              for name, entry in per_check.items()}
    return {"author": latest["author"], "at": latest["at"], "reason": latest["reason"],
            "checks": checks}


def prepare_acceptance(conn, task_id, expected_run_id, metadata):
    snapshot = _snapshot(conn, task_id)
    if snapshot is None:
        return False
    run_id, status, contract = snapshot
    if not contract or contract == "local-only":
        return None
    if status not in {"running", "ready", "blocked", "review"} or (expected_run_id is not None and run_id != expected_run_id):
        return False
    published_pr = metadata.get("published_pr") if isinstance(metadata, dict) else None
    match = _PR.fullmatch(published_pr) if isinstance(published_pr, str) else None
    # Publication binds once. Retrying cannot replace the task's PR with a green sibling.
    if match and contract == match[1]:
        with write_txn(conn):
            if _snapshot(conn, task_id) != snapshot:
                return False
            conn.execute("UPDATE tasks SET completion_contract=? WHERE id=?", (published_pr, task_id))
        snapshot = (run_id, status, published_pr)
        contract = published_pr
    # The assignee profile's gh login owns the repo: acceptance must not run as
    # the ambient login of whichever process completes the card (#122689).
    assignee = conn.execute("SELECT assignee FROM tasks WHERE id=?", (task_id,)).fetchone()["assignee"]
    waiver = _acceptance_waiver(conn, task_id, assignee, metadata)
    return snapshot, collect_acceptance(contract, published_pr, assignee=assignee, waiver=waiver)


def record_acceptance(conn, task_id, acceptance):
    """Called under complete_task's write_txn, before its terminal UPDATE."""
    from hermes_cli.kanban_db import _append_event
    snapshot, receipt = acceptance
    if _snapshot(conn, task_id) != snapshot:
        return False
    _append_event(conn, task_id, "pr_acceptance", receipt, run_id=snapshot[0])
    if not receipt["ok"]:
        detail = f"PR acceptance {receipt['classification']}: {receipt.get('detail', '')} {receipt['recovery']}"
        conn.execute("UPDATE tasks SET last_failure_error=? WHERE id=?", (detail, task_id))
    return receipt["ok"]
