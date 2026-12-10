"""Persist acceptance with the same ownership snapshot as the terminal write."""
from __future__ import annotations

import subprocess

from hermes_cli.kanban_db_connect import write_txn
from hermes_cli.kanban_pr_acceptance import (
    _PR,
    _GateAuthError,
    _assignee_profile_home,
    collect_acceptance,
    fault_receipt,
    pr_state,
)

_REBIND_RECOVERY = (
    "Point metadata.published_pr at the same-repository PR that carries the deliverable "
    "and passes the gate, then retry completion."
)

_DEFAULT_RECOVERY = (
    "Fix required failures, rerun infrastructure checks or wait, then retry completion. "
    "Use kanban_block if human input is needed; receipts remain on the task event log."
)


def _snapshot(conn, task_id):
    row = conn.execute("SELECT current_run_id, status, completion_contract FROM tasks WHERE id=?", (task_id,)).fetchone()
    return tuple(row) if row else None


def _refusal(published_pr, detail):
    return {"ok": False, "classification": "missing", "pr_url": published_pr,
            "detail": detail, "checks": [], "recovery": _REBIND_RECOVERY}


def _record_receipt(published_pr):
    """Esqueleto do recibo de leitura falha, idêntico ao de ``collect_acceptance``."""
    return {"ok": False, "classification": "missing", "head_sha": None,
            "pr_url": published_pr, "checks": [], "recovery": _DEFAULT_RECOVERY}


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
            )
        if contract_match[1] != candidate_match[1]:
            return snapshot, _refusal(
                published_pr,
                f"metadata.published_pr is in {candidate_match[1]}, a different repository than the "
                f"completion contract ({contract_match[1]}); a contract is never rebound across "
                "repositories.",
            )
        state = pr_state(contract, profile_home=_assignee_profile_home(assignee))
        if not (state["state"] == "CLOSED" and state["merged"] is False):
            return snapshot, _refusal(
                published_pr,
                f"The completion contract PR is {state['state']}, not closed without merge; a live "
                "or merged contract is never rebound.",
            )
        candidate = collect_acceptance(published_pr, published_pr, assignee=assignee)
        if candidate.get("ok") is not True:
            return snapshot, _refusal(
                published_pr,
                f"metadata.published_pr is not green (acceptance classification "
                f"{candidate.get('classification')!r}); the gate rebinds only to a successor it "
                "measures green.",
            )
    except _GateAuthError as exc:
        return snapshot, fault_receipt(_record_receipt(published_pr), exc, assignee)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError,
            RuntimeError, ImportError):
        # Nunca persiste o stderr do gh (credenciais/host); o recibo infra é acionável.
        return snapshot, fault_receipt(_record_receipt(published_pr), None, assignee)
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
    return snapshot, collect_acceptance(contract, published_pr, assignee=assignee)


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
