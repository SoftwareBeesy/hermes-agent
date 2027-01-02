"""``GET /ongoing`` — one bot's in-flight activities summed over every board.

The "Em andamento" pane follows the FOCUSED bot (a Hermes profile), not a single
board: the route scans every active board, keeps only the live statuses
(running/review/blocked/ready/todo/triage/scheduled) plus the cards it finished in
the last 24 h, and groups them by urgency so the pane can render without
re-deriving the order from the columns.
"""

from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


@pytest.fixture
def conn(kanban_home):
    c = kbc.connect()
    yield c
    c.close()


def _load_plugin_router():
    repo_root = Path(__file__).resolve().parents[2]
    plugin_file = repo_root / "plugins" / "kanban" / "dashboard" / "plugin_api.py"
    assert plugin_file.exists(), f"plugin file missing: {plugin_file}"
    spec = importlib.util.spec_from_file_location(
        "hermes_dashboard_plugin_kanban_ongoing_bot_test", plugin_file,
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.router


@pytest.fixture
def client(kanban_home):
    app = FastAPI()
    app.include_router(_load_plugin_router(), prefix="/api/plugins/kanban")
    return TestClient(app)


def _make(
    conn, title: str, *, status: str = "running", assignee: str = "bee-dev",
    block_kind: str | None = None, priority: int = 0, created_at: int | None = None,
    created_by: str | None = None, completed_at: int | None = None,
    session_id: str | None = None,
) -> str:
    tid = kb.create_task(
        conn, title=title, assignee=assignee, priority=priority, created_by=created_by,
        session_id=session_id,
    )
    conn.execute(
        "UPDATE tasks SET status = ?, block_kind = ?, priority = ?, completed_at = ? WHERE id = ?",
        (status, block_kind, priority, completed_at, tid),
    )
    if created_at is not None:
        conn.execute("UPDATE tasks SET created_at = ? WHERE id = ?", (created_at, tid))
    conn.commit()
    return tid


@pytest.fixture
def seeded(conn):
    """Default board + a second board, with a spread of live and history rows."""
    kb.create_board("beta", name="Beta Board")
    beta = kbc.connect(board="beta")

    try:
        default = {
            "run_old": _make(conn, "Run old", status="running", created_at=100),
            "run_new": _make(conn, "Run new", status="running", created_at=300),
            "review": _make(conn, "Awaiting review", status="review", created_at=200),
            "needs": _make(conn, "Needs a human", status="blocked", block_kind="needs_input", created_at=200),
            "stall": _make(conn, "Stalled", status="blocked", block_kind="transient", created_at=50),
            "ready": _make(conn, "High priority", status="ready", priority=9),
            "todo": _make(conn, "Mid priority", status="todo", priority=5),
            "triage": _make(conn, "Low priority", status="triage", priority=1),
            "done": _make(conn, "Finished", status="done"),
            "archived": _make(conn, "Archived", status="archived"),
            "other_bot": _make(conn, "Someone else's", status="running", assignee="jarvis"),
        }
        beta_ids = {
            "b_run": _make(beta, "Beta run", status="running", created_at=400),
            "b_dep": _make(beta, "Beta dependency", status="blocked", block_kind="dependency", created_at=10),
            "b_sched": _make(beta, "Beta scheduled", status="scheduled"),
            "b_done": _make(beta, "Beta finished", status="done"),
        }
        # A blocked row's age comes from its block event, not from started_at.
        kb._append_event(conn, default["needs"], "blocked")
        conn.commit()
    finally:
        beta.close()

    return {"default": default, "beta": beta_ids}


def test_ongoing_requires_assignee(client):
    for query in ("", "?assignee=", "?assignee=%20%20"):
        response = client.get(f"/api/plugins/kanban/ongoing{query}")
        assert response.status_code == 400, response.text
        assert response.json()["detail"] == "assignee is required"


def test_ongoing_unknown_board_is_404(client):
    response = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev", "board": "nope"})
    assert response.status_code == 404, response.text
    assert "nope" in response.json()["detail"]


def test_ongoing_sums_every_board_and_excludes_history(client, seeded):
    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()
    ids = seeded["default"]
    beta = seeded["beta"]

    assert body["assignee"] == "bee-dev"
    assert isinstance(body["now"], int) and body["now"] > 0
    assert [b["slug"] for b in body["boards"]] == ["default", "beta"]
    assert body["boards"][1]["name"] == "Beta Board"

    running = body["groups"]["running"]
    assert [row["id"] for row in running] == [ids["run_old"], ids["run_new"], beta["b_run"], ids["review"]]
    assert {row["board"] for row in running} == {"default", "beta"}
    assert all(row["board_name"] for row in running)

    blocked = body["groups"]["blocked"]
    # Operator waits first, then other work — each oldest block first.
    assert [row["id"] for row in blocked] == [ids["needs"], beta["b_dep"], ids["stall"]]
    assert [row["block_kind"] for row in blocked] == ["needs_input", "dependency", "transient"]
    assert [row["while_waiting"] for row in blocked] == ["operator", "work", "unknown"]
    assert isinstance(blocked[0]["blocked_at"], int)
    assert blocked[0]["board"] == "default"
    assert blocked[0]["block_reason"] is None
    assert blocked[0]["block_reason_at"] == blocked[0]["blocked_at"]

    queue = body["groups"]["queue"]
    assert [row["id"] for row in queue] == [ids["ready"], ids["todo"], ids["triage"], beta["b_sched"]]
    assert beta["b_sched"] in {row["id"] for row in queue}

    every_live = {row["id"] for group in body["groups"].values() for row in group}
    assert ids["done"] not in every_live
    assert ids["archived"] not in every_live
    assert ids["other_bot"] not in every_live
    assert beta["b_done"] not in every_live

    assert body["groups"]["done"] == []
    assert body["counts"] == {
        "running": 4, "blocked": 3, "queue": 4, "done": 0, "waiting": 2, "delegated": 0,
        "waiting_operator": 1, "waiting_work": 2,
    }


def test_ongoing_board_filter_leans_on_one_board(client, seeded):
    body = client.get(
        "/api/plugins/kanban/ongoing", params={"assignee": "bee-dev", "board": "beta"},
    ).json()

    assert [b["slug"] for b in body["boards"]] == ["beta"]
    assert {row["board"] for group in body["groups"].values() for row in group} == {"beta"}
    assert [row["id"] for row in body["groups"]["running"]] == [seeded["beta"]["b_run"]]
    assert [row["id"] for row in body["groups"]["blocked"]] == [seeded["beta"]["b_dep"]]


def test_ongoing_empty_bot_still_lists_scanned_boards(client, seeded):
    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "nobody"}).json()

    assert body["groups"] == {"running": [], "blocked": [], "queue": [], "done": []}
    assert body["counts"] == {
        "running": 0, "blocked": 0, "queue": 0, "done": 0, "waiting": 0, "delegated": 0,
        "waiting_operator": 0, "waiting_work": 0,
    }
    assert [b["slug"] for b in body["boards"]] == ["default", "beta"]


def test_ongoing_sums_delegated_cards_with_owner_and_origin(client, conn):
    own = _make(conn, "Own work", status="running", assignee="bee-dev")
    delegated = _make(conn, "Delegated work", status="todo", assignee="jarvis", created_by="bee-dev")
    unassigned = _make(conn, "Delegated, no owner", status="ready", assignee=None, created_by="bee-dev")
    foreign = _make(conn, "Not ours", status="running", assignee="jarvis")
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()
    rows = {row["id"]: row for group in body["groups"].values() for row in group}

    assert set(rows) == {own, delegated, unassigned}
    assert foreign not in rows
    assert rows[own]["origin"] == "own"
    assert rows[own]["owner"] == "bee-dev"
    assert rows[delegated]["origin"] == "delegated"
    assert rows[delegated]["owner"] == "jarvis"
    assert rows[unassigned]["origin"] == "delegated"
    assert rows[unassigned]["owner"] is None
    assert body["assignee"] == "bee-dev"
    assert body["counts"]["delegated"] == 2


def test_ongoing_dedups_a_card_both_owned_and_created_by_the_bot(client, conn):
    both = _make(conn, "Both", status="running", assignee="bee-dev", created_by="bee-dev")
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()
    ids = [row["id"] for group in body["groups"].values() for row in group]

    assert ids.count(both) == 1
    row = next(r for group in body["groups"].values() for r in group if r["id"] == both)
    assert row["origin"] == "own"
    assert body["counts"]["delegated"] == 0


def test_ongoing_done_is_the_last_24h_owned_by_the_bot_newest_first(client, conn):
    now = int(time.time())
    hour = 60 * 60
    fresh = _make(conn, "Finished 23h ago", status="done", completed_at=now - 23 * hour)
    stale = _make(conn, "Finished 25h ago", status="done", completed_at=now - 25 * hour)
    archived = _make(conn, "Archived recently", status="archived", completed_at=now - hour)
    foreign = _make(
        conn, "Other bot finished", status="done", assignee="jarvis", created_by="jarvis",
        completed_at=now - hour,
    )
    delegated = _make(
        conn, "Delegated and finished", status="done", assignee="jarvis", created_by="bee-dev",
        completed_at=now - 2 * hour,
    )
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()
    done = body["groups"]["done"]

    # 23 h inside the window, 25 h outside it; archived and another bot's card never
    # enter. Done is recency-ordered (newest completion first) across boards.
    assert [row["id"] for row in done] == [delegated, fresh]
    assert body["counts"]["done"] == 2
    assert body["groups"]["running"] == []

    rows = {row["id"]: row for row in done}
    assert rows[fresh]["origin"] == "own"
    assert rows[fresh]["owner"] == "bee-dev"
    assert rows[fresh]["completed_at"] == now - 23 * hour
    assert rows[delegated]["origin"] == "delegated"
    assert rows[delegated]["owner"] == "jarvis"
    assert stale not in rows and archived not in rows and foreign not in rows

    # Recent-done history does not move the live "with others" count.
    assert body["counts"]["delegated"] == 0



def test_ongoing_block_reason_reads_the_latest_blocked_event(client, conn):
    latest = _make(conn, "Carries a written reason", status="blocked", block_kind="needs_input")
    no_payload = _make(conn, "Blocked without a payload", status="blocked", block_kind="capability")
    broken = _make(conn, "Broken payload", status="blocked", block_kind=None)

    kb._append_event(conn, latest, "blocked", {"reason": "old reason"})
    kb._append_event(conn, latest, "blocked", {"reason": "preciso do OK do Carlos para o deploy"})
    kb._append_event(conn, no_payload, "blocked")
    conn.execute(
        "INSERT INTO task_events (task_id, kind, payload, created_at) VALUES (?, 'blocked', ?, ?)",
        (broken, "{not json", 1),
    )
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()
    rows = {row["id"]: row for row in body["groups"]["blocked"]}

    assert rows[latest]["block_reason"] == "preciso do OK do Carlos para o deploy"
    assert isinstance(rows[latest]["block_reason_at"], int)
    # No payload and a broken payload never drop the route: both read as null.
    assert rows[no_payload]["block_reason"] is None
    assert isinstance(rows[no_payload]["block_reason_at"], int)
    assert rows[broken]["block_reason"] is None


def test_ongoing_block_reason_clips_long_text_on_a_word_boundary(client, conn):
    tid = _make(conn, "Long reason", status="blocked", block_kind="needs_input")
    words = "palavra " * 40  # 320 chars, every word 7 chars + space
    kb._append_event(conn, tid, "blocked", {"reason": words.strip()})
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()
    reason = next(row for row in body["groups"]["blocked"] if row["id"] == tid)["block_reason"]

    assert reason is not None
    assert len(reason) <= 160
    assert reason.endswith("palavra")


def test_ongoing_while_waiting_is_classified_on_the_server(client, conn):
    needs = _make(conn, "Needs input", status="blocked", block_kind="needs_input", created_at=10)
    capability = _make(conn, "Needs capability", status="blocked", block_kind="capability", created_at=20)
    dependency = _make(conn, "Waits on a parent", status="blocked", block_kind="dependency", created_at=30)
    untyped = _make(conn, "Untyped stall", status="blocked", block_kind=None, created_at=40)
    transient = _make(conn, "Transient stall", status="blocked", block_kind="transient", created_at=50)
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()
    rows = body["groups"]["blocked"]
    by_id = {row["id"]: row for row in rows}

    assert by_id[needs]["while_waiting"] == "operator"
    assert by_id[capability]["while_waiting"] == "operator"
    assert by_id[dependency]["while_waiting"] == "work"
    assert by_id[untyped]["while_waiting"] == "unknown"
    assert by_id[transient]["while_waiting"] == "unknown"

    # Operator waits lead, then other work; the unknown kinds fold into work.
    assert [row["id"] for row in rows] == [needs, capability, dependency, untyped, transient]

    counts = body["counts"]
    assert counts["waiting_operator"] == 2
    assert counts["waiting_work"] == 3
    assert counts["waiting_operator"] + counts["waiting_work"] == len(rows)


# --- subject grouping ---------------------------------------------------------

def test_ongoing_subject_is_the_first_bracketed_title_prefix(client, conn):
    kit = _make(conn, "[kit] deploy the panel", status="running")
    spaced = _make(conn, "[  runbook  ] roll it back", status="todo")
    empty = _make(conn, "[] no subject", status="ready")
    blank = _make(conn, "[   ] blanks", status="ready")
    unclosed = _make(conn, "[kit no closing bracket", status="ready")
    no_prefix = _make(conn, "plain title", status="ready")
    second = _make(conn, "[one] then [two]", status="ready")
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()
    rows = {row["id"]: row for group in body["groups"].values() for row in group}

    assert rows[kit]["subject"] == "kit"
    assert rows[spaced]["subject"] == "runbook"
    assert rows[second]["subject"] == "one"
    assert rows[empty]["subject"] is None
    assert rows[blank]["subject"] is None
    assert rows[unclosed]["subject"] is None
    assert rows[no_prefix]["subject"] is None


def test_ongoing_subject_is_capped_at_40_chars(client, conn):
    tid = _make(conn, f"[{'x' * 60}] long prefix", status="running")
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()
    row = next(row for group in body["groups"].values() for row in group if row["id"] == tid)

    assert row["subject"] == "x" * 40
    assert len(row["subject"]) == 40


def test_ongoing_subjects_summary_orders_live_total_name_then_null(client, conn):
    now = int(time.time())
    _make(conn, "[alpha] a1", status="running")
    _make(conn, "[alpha] a2", status="blocked", block_kind="needs_input")
    _make(conn, "[beta] b1", status="running")
    _make(conn, "[beta] b2", status="todo")
    _make(conn, "[gamma] g1", status="ready")
    _make(conn, "[delta] shipped", status="done", completed_at=now)
    _make(conn, "no subject 1", status="running")
    _make(conn, "no subject 2", status="running")
    _make(conn, "no subject 3", status="todo")
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()

    # Live total desc (done never decides), then name asc, and "Sem assunto" last.
    assert [s["subject"] for s in body["subjects"]] == ["alpha", "beta", "gamma", "delta", None]
    counts = {s["subject"]: s["counts"] for s in body["subjects"]}
    assert counts["alpha"] == {"running": 1, "blocked": 1, "queue": 0, "done": 0}
    assert counts["beta"] == {"running": 1, "blocked": 0, "queue": 1, "done": 0}
    assert counts["gamma"] == {"running": 0, "blocked": 0, "queue": 1, "done": 0}
    assert counts["delta"] == {"running": 0, "blocked": 0, "queue": 0, "done": 1}
    assert counts[None] == {"running": 2, "blocked": 0, "queue": 1, "done": 0}
    # Every row is accounted for in exactly one subject bucket.
    assert sum(sum(c.values()) for c in counts.values()) == sum(
        len(group) for group in body["groups"].values())


# --- conversation scope -------------------------------------------------------

def test_ongoing_session_scope_splits_the_focused_conversation(client, conn):
    now = int(time.time())
    running = _make(conn, "In conversation", status="running", session_id="S")
    done = _make(conn, "Done in conversation", status="done", session_id="S", completed_at=now)
    legacy = _make(conn, "Predates the link", status="running")
    other = _make(conn, "Another conversation", status="running", session_id="T")
    conn.commit()

    # Surrounding whitespace from a query string is not a conversation id.
    body = client.get(
        "/api/plugins/kanban/ongoing", params={"assignee": "bee-dev", "session_id": "  S  "},
    ).json()

    assert body["scope"] == "conversation"
    rows = {row["id"]: row for group in body["groups"].values() for row in group}
    # Every row is still returned; the pane filters, the route never hides one.
    assert set(rows) == {running, done, legacy, other}
    assert rows[running]["session_id"] == "S"
    assert rows[done]["session_id"] == "S"
    assert rows[other]["session_id"] == "T"
    assert rows[legacy]["session_id"] is None
    assert body["counts"]["in_conversation"] == 2
    assert body["counts"]["no_conversation"] == 1


def test_ongoing_without_session_is_the_profile_readout(client, conn):
    _make(conn, "In conversation", status="running", session_id="S")
    _make(conn, "Predates the link", status="running")
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()

    assert body["scope"] == "profile"
    assert "in_conversation" not in body["counts"]
    assert "no_conversation" not in body["counts"]
    assert len(body["groups"]["running"]) == 2


def test_ongoing_an_empty_session_id_reads_as_no_conversation(client, conn):
    legacy = _make(conn, "Stored as empty, not null", status="running", session_id="")
    conn.commit()

    body = client.get("/api/plugins/kanban/ongoing", params={"assignee": "bee-dev"}).json()
    row = next(row for group in body["groups"].values() for row in group if row["id"] == legacy)

    assert row["session_id"] is None


def test_ongoing_delegated_done_card_appears_in_the_creator_and_session_slice(client, conn):
    now = int(time.time())
    tid = _make(
        conn, "Delegated and finished", status="done", assignee="jarvis",
        created_by="bee-dev", session_id="S", completed_at=now - 60,
    )
    conn.commit()

    body = client.get(
        "/api/plugins/kanban/ongoing", params={"assignee": "bee-dev", "session_id": "S"},
    ).json()
    done = body["groups"]["done"]
    row = next(r for r in done if r["id"] == tid)

    assert row["session_id"] == "S"
    assert row["origin"] == "delegated"
    assert row["owner"] == "jarvis"
    assert body["counts"]["in_conversation"] == 1
    assert body["counts"]["no_conversation"] == 0
