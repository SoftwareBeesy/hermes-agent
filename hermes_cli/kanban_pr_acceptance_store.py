"""Persist acceptance with the same ownership snapshot as the terminal write."""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone

from hermes_cli.kanban_db_connect import write_txn
from hermes_cli.kanban_pr_acceptance import (
    _PR,
    _GateAuthError,
    _assignee_profile_home,
    acceptance_receipt,
    collect_acceptance,
    fault_receipt,
    pr_state,
    stamp_identity,
)

_REBIND_RECOVERY = (
    "Point metadata.published_pr at the same-repository PR that carries the deliverable "
    "and passes the gate, then retry completion."
)

_WAIVER_BLOCK = re.compile(r"```waiver[ \t]*\n(.*?)```", re.S)
_PROOF_BLOCK = re.compile(r"```proof[ \t]*\n(.*?)```", re.S)
_SHA_RE = re.compile(r"[0-9a-fA-F]{40}")


def _snapshot(conn, task_id):
    row = conn.execute("SELECT current_run_id, status, completion_contract FROM tasks WHERE id=?", (task_id,)).fetchone()
    return tuple(row) if row else None


def _refusal(published_pr, detail, assignee):
    receipt = stamp_identity(acceptance_receipt(published_pr, assignee,
                                                recovery=_REBIND_RECOVERY), assignee)
    receipt["detail"] = detail
    return receipt


def _fault_receipt(published_pr, assignee, exc):
    return fault_receipt(
        stamp_identity(acceptance_receipt(published_pr, assignee), assignee), exc, assignee)


def _rebind_dead_contract(conn, task_id, snapshot, contract, published_pr, assignee):
    """Rebind a contract stuck on a closed-without-merge PR once, to a green PR in the
    same repository that ``metadata.published_pr`` declares.

    Every guard is measured before any write; a refusal leaves the card untouched
    (contract intact, no event). The refusal receipt still carries the keys
    ``record_acceptance`` reads, so the failure is recorded as ``missing`` and never
    as a GitHub-infrastructure error.

    The ``published_pr`` is-not-a-PR guard serves the direct caller: the public path
    (``prepare_acceptance``) already filters a non-PR match, so only a direct call
    reaches it. It is proven by
    ``test_rebind_guard_refuses_non_pr_published_pr_before_any_read``.

    A failed acceptance read (``gh`` refused or unavailable) becomes a classified
    receipt — auth vs infra — instead of escaping ``prepare_acceptance``; the card is
    still left untouched because the only write is the rebind below. The ``try``
    covers only those ``gh`` reads; a local SQLite failure in the rebind is not a
    receipt — ``write_txn`` rolls the rebind back and the error propagates.
    """
    contract_match = _PR.fullmatch(contract)
    try:
        candidate_match = _PR.fullmatch(published_pr)
        if not candidate_match:
            return snapshot, _refusal(
                published_pr,
                f"metadata.published_pr is not a GitHub PR URL: {published_pr!r}; it must be "
                "the exact same-repository PR URL that carries the deliverable.",
                assignee,
            )
        if contract_match[1] != candidate_match[1]:
            return snapshot, _refusal(
                published_pr,
                f"metadata.published_pr is in {candidate_match[1]}, a different repository than the "
                f"completion contract ({contract_match[1]}); a contract is never rebound across "
                "repositories.",
                assignee,
            )
        state = pr_state(contract, profile_home=_assignee_profile_home(assignee))
        if not (state["state"] == "CLOSED" and state["merged"] is False):
            return snapshot, _refusal(
                published_pr,
                f"The completion contract PR is {state['state']}, not closed without merge; a live "
                "or merged contract is never rebound.",
                assignee,
            )
        candidate = collect_acceptance(published_pr, published_pr, assignee=assignee)
        if candidate.get("ok") is not True:
            return snapshot, _refusal(
                published_pr,
                f"metadata.published_pr is not green (acceptance classification "
                f"{candidate.get('classification')!r}); the gate rebinds only to a successor it "
                "measures green.",
                assignee,
            )
    except _GateAuthError as exc:
        return snapshot, _fault_receipt(published_pr, assignee, exc)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError,
            RuntimeError, ImportError):
        # Nunca persiste o stderr do gh (credenciais/host); o recibo infra é acionável.
        return snapshot, _fault_receipt(published_pr, assignee, None)
    # Daqui para baixo o único subsistema é o SQLite local: falha de escrita não é
    # recibo do GitHub. O write_txn desfaz o rebind e o erro propaga, então o card
    # fica com o contrato intacto e sem evento — nunca um `infra` que culpa o `gh`.
    prior = conn.execute(
        "SELECT count(*) FROM task_events WHERE task_id=? AND kind='contract_rebound'",
        (task_id,),
    ).fetchone()[0]
    if prior >= 1:
        return snapshot, _refusal(
            published_pr,
            "This card already has a contract_rebound event; at most one sanctioned rebind per card.",
            assignee,
        )
    from hermes_cli.kanban_db import _append_event

    run_id, status, _ = snapshot
    with write_txn(conn):
        if _snapshot(conn, task_id) != snapshot:
            return False
        conn.execute("UPDATE tasks SET completion_contract=? WHERE id=?", (published_pr, task_id))
        _append_event(conn, task_id, "contract_rebound", {
            "from": contract,
            "to": published_pr,
            "reason": "The contract PR was closed without merge; metadata.published_pr is the "
                      "same-repository PR the gate measured green.",
            "evidence_pr_url": published_pr,
            "source": "prepare_acceptance",
        }, run_id=run_id)
    return (run_id, status, published_pr), candidate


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
    # The assignee profile's gh login owns the repo: every acceptance read, including
    # the dead-contract probe below, runs as that profile (#122689).
    assignee = conn.execute("SELECT assignee FROM tasks WHERE id=?", (task_id,)).fetchone()["assignee"]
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
    # A contract stuck on a closed-without-merge PR is rebound once, at completion, to a
    # same-repository green successor the card declares via metadata.published_pr.
    if _PR.fullmatch(contract) and match and published_pr != contract:
        return _rebind_dead_contract(conn, task_id, snapshot, contract, published_pr, assignee)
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
