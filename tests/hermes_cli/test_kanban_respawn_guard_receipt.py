"""PR-acceptance receipts must never trip the credential blocker (DSPGATE1/R1).

``record_acceptance`` stores the failed receipt verbatim in
``last_failure_error`` and the receipt quotes required-check names, including
"spike auth probe". The prose blocker regex saw the word "auth" and parked a
healthy card forever (card t_a1f71a80, #117009).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_dispatch as kbd
from hermes_cli.kanban_db_respawn_guard import _acceptance_receipt_class

RECEIPT = (
    "PR acceptance infra: Required checks satisfied; 2 required check(s) concluded "
    "skipped/neutral, which GitHub counts as passing: no spikes/** into production "
    "branch=skipped, spike auth probe (non-blocking)=skipped Fix required failures, "
    "rerun infrastructure checks or wait, then retry completion. Use kanban_block if "
    "human input is needed; receipts remain on the task event log."
)


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


def _seed_error(conn, error_text: str) -> str:
    tid = kb.create_task(conn, title="guard", assignee="default")
    conn.execute(
        "UPDATE tasks SET last_failure_error=? WHERE id=?", (error_text, tid),
    )
    conn.commit()
    return tid


def test_acceptance_receipt_with_auth_check_name_is_not_a_blocker(kanban_home, monkeypatch):
    monkeypatch.setenv("HERMES_KANBAN_RATE_LIMIT_COOLDOWN_SECONDS", "0")
    with kbc.connect() as conn:
        tid = _seed_error(conn, RECEIPT)
        assert _acceptance_receipt_class(RECEIPT) == "infra"
        assert kbd.check_respawn_guard(conn, tid) is None


@pytest.mark.parametrize(
    "detail",
    [
        "gh authentication failed while reading required checks",
        "the acceptance wrapper refused the read",
    ],
)
def test_auth_classified_acceptance_receipt_still_blocks(
    kanban_home, monkeypatch, detail,
):
    monkeypatch.setenv("HERMES_KANBAN_RATE_LIMIT_COOLDOWN_SECONDS", "0")
    receipt = f"PR acceptance auth: {detail} Fix the profile's GitHub access and retry completion."
    with kbc.connect() as conn:
        tid = _seed_error(conn, receipt)
        assert _acceptance_receipt_class(receipt) == "auth"
        assert kbd.check_respawn_guard(conn, tid) == "blocker_auth"


@pytest.mark.parametrize(
    "error_text",
    [
        "spike auth probe (non-blocking)=skipped",
        "auth probe on the spike branch=neutral",
    ],
)
def test_bare_auth_word_in_check_prose_is_not_a_blocker(
    kanban_home, monkeypatch, error_text,
):
    monkeypatch.setenv("HERMES_KANBAN_RATE_LIMIT_COOLDOWN_SECONDS", "0")
    with kbc.connect() as conn:
        tid = _seed_error(conn, error_text)
        assert kbd.check_respawn_guard(conn, tid) is None


def test_auth_failure_without_a_status_code_still_blocks(kanban_home, monkeypatch):
    monkeypatch.setenv("HERMES_KANBAN_RATE_LIMIT_COOLDOWN_SECONDS", "0")
    with kbc.connect() as conn:
        tid = _seed_error(conn, "auth failed while refreshing the provider token")
        assert kbd.check_respawn_guard(conn, tid) == "blocker_auth"