"""The ``active_pr`` respawn guard measures the cited PR's state.

A MERGED/CLOSED PR is a finished delivery: holding the card for a full day only
starves it. A live OPEN PR (or an unmeasured one) must still hold, exactly as
before, so the guard never duplicates an implementation. No test may reach
GitHub: the ``pr_state`` source is stubbed at the acceptance module.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_respawn_guard as kbrg
from hermes_cli import kanban_pr_acceptance as kpa

PR1 = "https://github.com/SoftwareBeesy/hermes-agent/pull/1"
PR2 = "https://github.com/SoftwareBeesy/hermes-agent/pull/2"
REPO = "SoftwareBeesy/hermes-agent"


@pytest.fixture
def conn(tmp_path: Path):
    db = kbc.connect(tmp_path / "kanban.db")
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def _clear_pr_state_cache():
    kbrg._reset_pr_state_cache()
    yield
    kbrg._reset_pr_state_cache()


def _card(conn, title: str, urls: tuple[str, ...] = (), at: int | None = None) -> str:
    task_id = kb.create_task(conn, title=title, assignee="dev")
    stamp = int(time.time()) if at is None else at
    for url in urls:
        conn.execute(
            "INSERT INTO task_comments (task_id, author, body, created_at) VALUES (?, 'dev', ?, ?)",
            (task_id, f"opened {url}", stamp),
        )
    return task_id


def _patch_states(monkeypatch, state):
    """Stub ``pr_state`` at its source; returns the list of probed URLs.

    ``state`` may be a state string, a ``{url: state}`` mapping, or a callable.
    """
    calls: list[str] = []

    def fake_pr_state(url, *, profile_home=None):
        calls.append(url)
        if callable(state):
            resolved = state(url)
        elif isinstance(state, dict):
            resolved = state[url]
        else:
            resolved = state
        return {"repo": REPO, "number": 1, "state": resolved, "merged": resolved == "MERGED"}

    monkeypatch.setattr(kpa, "pr_state", fake_pr_state)
    monkeypatch.setattr(kpa, "_assignee_profile_home", lambda assignee: "/fake-home")
    return calls


def test_open_pr_holds(conn, monkeypatch) -> None:
    task_id = _card(conn, "open", urls=(PR1,))
    _patch_states(monkeypatch, "OPEN")
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"


def test_merged_pr_frees(conn, monkeypatch) -> None:
    task_id = _card(conn, "merged", urls=(PR1,))
    _patch_states(monkeypatch, "MERGED")
    assert kbrg.check_respawn_guard(conn, task_id) is None


def test_closed_pr_frees(conn, monkeypatch) -> None:
    task_id = _card(conn, "closed", urls=(PR1,))
    _patch_states(monkeypatch, "CLOSED")
    assert kbrg.check_respawn_guard(conn, task_id) is None


def test_one_open_one_merged_holds(conn, monkeypatch) -> None:
    task_id = _card(conn, "mixed", urls=(PR1, PR2))
    _patch_states(monkeypatch, {PR1: "OPEN", PR2: "MERGED"})
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"


@pytest.mark.parametrize(
    "make_exc",
    [
        lambda: kpa._GateAuthError("no login for this profile"),
        lambda: subprocess.CalledProcessError(1, ["gh", "api"], stderr="HTTP 502: bad gateway"),
        lambda: KeyError("state"),
        lambda: RuntimeError("boom"),
    ],
    ids=["gate-auth", "gh-5xx", "key-error", "runtime"],
)
def test_raising_probe_never_escapes(conn, monkeypatch, make_exc) -> None:
    task_id = _card(conn, "raising", urls=(PR1,))
    exc = make_exc()

    def fake_pr_state(url, *, profile_home=None):
        raise exc

    monkeypatch.setattr(kpa, "pr_state", fake_pr_state)
    monkeypatch.setattr(kpa, "_assignee_profile_home", lambda assignee: "/fake-home")
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"


def test_unmeasured_pr_holds(conn, monkeypatch) -> None:
    task_id = _card(conn, "unmeasured", urls=(PR1,))
    monkeypatch.setattr(kbrg, "_pr_state_for_guard", lambda url, assignee: None)
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"


def test_later_handoff_wins_without_probing(conn, monkeypatch) -> None:
    stamp = int(time.time())
    task_id = _card(conn, "handoff", urls=(PR1,), at=stamp)
    conn.execute(
        "INSERT INTO task_events (task_id, kind, payload, created_at) VALUES "
        "(?, 'assigned', '{\"assignee\": \"ops\", \"from\": \"dev\"}', ?)",
        (task_id, stamp + 1),
    )
    calls: list[str] = []

    def boom(url, assignee):
        calls.append(url)
        raise AssertionError("handoff must win before any network probe")

    monkeypatch.setattr(kbrg, "_pr_state_for_guard", boom)
    assert kbrg.check_respawn_guard(conn, task_id) is None
    assert calls == []


def test_cache_measures_once_per_url(conn, monkeypatch) -> None:
    task_id = _card(conn, "cached", urls=(PR1,))
    calls = _patch_states(monkeypatch, "OPEN")
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"
    assert calls == [PR1]


def test_terminal_state_stays_cached(conn, monkeypatch) -> None:
    task_id = _card(conn, "merged-cached", urls=(PR1,))
    calls = _patch_states(monkeypatch, "MERGED")
    assert kbrg.check_respawn_guard(conn, task_id) is None
    assert kbrg.check_respawn_guard(conn, task_id) is None
    assert calls == [PR1]


def test_probe_cap_fails_closed(conn, monkeypatch) -> None:
    urls = tuple(f"https://github.com/SoftwareBeesy/hermes-agent/pull/{n}" for n in range(1, 10))
    task_id = _card(conn, "many", urls=urls)
    calls = _patch_states(monkeypatch, "OPEN")
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"
    assert len(calls) <= kbrg._RESPAWN_GUARD_PR_PROBE_LIMIT


@pytest.mark.parametrize("missing", ["pr_state", "_assignee_profile_home"])
def test_unimportable_acceptance_name_fails_closed(conn, monkeypatch, missing) -> None:
    """O import tardio está DENTRO do try: nome ausente no módulo de aceite vira ``"active_pr"``."""
    task_id = _card(conn, f"import-broken-{missing}", urls=(PR1,))
    monkeypatch.delattr(kpa, missing)
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"


def test_unimportable_acceptance_module_fails_closed(conn, monkeypatch) -> None:
    """Erro no import do módulo inteiro (``None`` em ``sys.modules``) também é fail closed."""
    task_id = _card(conn, "import-broken-module", urls=(PR1,))
    monkeypatch.setitem(sys.modules, "hermes_cli.kanban_pr_acceptance", None)
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"

def _comment(conn, task_id, body: str, at: int) -> None:
    conn.execute(
        "INSERT INTO task_comments (task_id, author, body, created_at) VALUES (?, 'dev', ?, ?)",
        (task_id, body, at),
    )


def _event(conn, task_id, kind: str, at: int) -> None:
    conn.execute(
        "INSERT INTO task_events (task_id, kind, payload, created_at) VALUES (?, ?, '{}', ?)",
        (task_id, kind, at),
    )


def test_declared_target_pr_frees(conn, monkeypatch) -> None:
    task_id = _card(conn, "declared-target", urls=(PR1,))
    _comment(conn, task_id, f"opera_pr: {PR1}", int(time.time()))
    calls = _patch_states(monkeypatch, "OPEN")
    assert kbrg.check_respawn_guard(conn, task_id) is None
    assert calls == []


def test_declared_target_does_not_free_third_party_pr(conn, monkeypatch) -> None:
    task_id = _card(conn, "declared-other", urls=(PR1,))
    _comment(conn, task_id, f"opera_pr: {PR2}", int(time.time()))
    calls = _patch_states(monkeypatch, "OPEN")
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"
    assert calls == [PR1]


def test_operator_unblock_after_mention_frees(conn, monkeypatch) -> None:
    stamp = int(time.time())
    task_id = _card(conn, "unblock-after", urls=(PR1,), at=stamp)
    _event(conn, task_id, "unblocked", stamp + 1)
    calls = _patch_states(monkeypatch, "OPEN")
    assert kbrg.check_respawn_guard(conn, task_id) is None
    assert calls == []


def test_unblock_before_mention_still_holds(conn, monkeypatch) -> None:
    stamp = int(time.time())
    task_id = _card(conn, "unblock-before", urls=(PR1,), at=stamp)
    _event(conn, task_id, "unblocked", stamp - 100)
    _patch_states(monkeypatch, "OPEN")
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"


@pytest.mark.parametrize("kind", ["promoted", "reclaimed", "status", "edited"])
def test_dispatcher_events_after_mention_do_not_free(conn, monkeypatch, kind) -> None:
    stamp = int(time.time())
    task_id = _card(conn, f"dispatcher-{kind}", urls=(PR1,), at=stamp)
    _event(conn, task_id, kind, stamp + 1)
    _patch_states(monkeypatch, "OPEN")
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"


def test_malformed_target_marker_stays_closed(conn, monkeypatch) -> None:
    task_id = _card(conn, "malformed-target", urls=(PR1,))
    _comment(conn, task_id, "opera_pr: https://example.com/x", int(time.time()))
    _patch_states(monkeypatch, "OPEN")
    assert kbrg.check_respawn_guard(conn, task_id) == "active_pr"
