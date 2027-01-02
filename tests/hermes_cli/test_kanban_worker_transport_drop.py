"""A dropped transport is retried, and a worker whose owner never comes back leaves 74.

Two distinct host faults, neither of them the card's:

* a socket that dies mid-turn only loses the connection, not the attempt: the worker redials and
  re-reads the same admission, so ``run()`` still returns the receipt's exit code;
* an owner silent past ``OWNER_WAIT_S`` is given up on with the owner-lost exit code (74) and one
  stderr marker line, never a traceback and never exit 1 (which the dispatcher books as a card
  failure and the breaker counts).
"""

import asyncio
import os
from contextlib import asynccontextmanager

import pytest
from websockets.exceptions import InvalidMessage

from hermes_cli import gateway_client, kanban_worker_client, kanban_db


class _Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now


class _Owner:
    """Scripted owner: one step per dial/receipt/submit (None succeeds, an exception raises)."""

    def __init__(self, connects=(), receipts=(), submits=(), after=None):
        self.connects, self.receipts, self.submits = list(connects), list(receipts), list(submits)
        self.after = after
        self.calls = []
        self.dials = 0

    @staticmethod
    def _step(steps, default=None):
        step = steps.pop(0) if steps else default
        if callable(step):
            step = step()
        if isinstance(step, Exception):
            raise step
        return step

    def connect(self):
        owner = self

        @asynccontextmanager
        async def _connect():
            owner.dials += 1
            owner._step(owner.connects, owner.after)

            class _Client:
                def __init__(self):
                    self.events = asyncio.Queue()

                async def rpc(self, method, **params):
                    owner.calls.append(method)
                    if method == "kanban.run":
                        owner._step(owner.submits)
                        return {"session_id": "s1",
                                "receipt": {"status": "pending", "admission_id": "a1"}}
                    assert params == {"session_id": "s1", "admission_id": "a1"}
                    return {"status": owner._step(owner.receipts, "terminal")}

            yield _Client()

        return _connect


@pytest.fixture
def clock(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(kanban_worker_client.time, "monotonic", clock.monotonic)

    async def _sleep(seconds):
        clock.now += seconds

    monkeypatch.setattr(kanban_worker_client.asyncio, "sleep", _sleep)
    return clock


@pytest.fixture(autouse=True)
def _worker_env(monkeypatch, tmp_path):
    monkeypatch.delenv("HERMES_TUI_GATEWAY_URL", raising=False)
    from gateway import session_kanban
    monkeypatch.setattr(session_kanban, "worker_result",
                        lambda *_: {"exit_code": 7, "last_output": "card closed"})
    return tmp_path


@pytest.mark.asyncio
@pytest.mark.parametrize("drop", [
    InvalidMessage("did not receive a valid HTTP response"),
    EOFError(),
], ids=["websocket-drop", "eof"])
async def test_transport_drop_resumes_the_same_attempt(monkeypatch, _worker_env, clock, drop):
    # The receipt read dies, the redial succeeds: the same admission is read again (no second
    # kanban.run) and run() still returns the receipt's exit code.
    owner = _Owner(connects=[None, None], receipts=["pending", drop, "terminal"])
    monkeypatch.setattr(gateway_client, "connect_gateway", owner.connect())

    assert await kanban_worker_client.run({"task_id": "t1"}, str(_worker_env / "kanban.db")) == 7
    assert owner.calls.count("kanban.run") == 1
    assert owner.dials == 2


def test_owner_lost_is_not_a_card_failure(monkeypatch):
    from hermes_cli import kanban_db_dispatch as dispatch

    assert dispatch._exit_code_kind(74) == ("owner_lost", 74)
    dead = dispatch._classify_dead_worker_exit(999, "host:1", 74)
    assert dead.kind == "owner_lost" and dead.code == 74
    # Same neutral booking as rate_limited: the card is requeued, not charged a failure.
    assert dead.rate_limited is True
    assert dead.protocol_violation is False and dead.terminal_provider is False
    assert dead.run_outcome == "rate_limited"
    assert dead.event_payload.get("owner_lost") is True
    assert dead.error_text == "worker lost the gateway (exit 74); worker log unreadable"


def test_owner_lost_quotes_the_worker_marker_when_the_log_is_readable():
    from hermes_cli import kanban_db_dispatch as dispatch

    path = kanban_db.worker_log_path("t9", board="test-board")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "some earlier line\n"
        f"{kanban_db.KANBAN_OWNER_LOST_MARKER}: Kanban owner silent for 180s: "
        "owner went away (drops=4, silencio=180s)\n",
        encoding="utf-8",
    )

    dead = dispatch._classify_dead_worker_exit(999, "host:1", 74, task_id="t9", board="test-board")
    assert dead.kind == "owner_lost"
    assert dead.rate_limited is True
    assert "drops=4" in dead.error_text
    assert dead.error_text.startswith("worker lost the gateway: ")
    assert "unreadable" not in dead.error_text


def test_give_up_exits_with_owner_lost(monkeypatch, _worker_env, clock, capsys):
    # A silent owner: the first receipt read drops and the wait is already spent, so the worker
    # gives up after a single drop. _submit is the process boundary: exit 74, marker on stderr.
    # 1.1.2's _submit first adopts this worker PID against the board db; this test exercises the
    # owner-lost boundary, so the adoption is stubbed out instead of constructing a real board.
    monkeypatch.setattr(kanban_worker_client, "_register_worker", lambda *_: True)
    monkeypatch.setattr(kanban_worker_client, "OWNER_WAIT_S", 0.0)
    owner = _Owner(connects=[None], receipts=[EOFError()])
    monkeypatch.setattr(gateway_client, "connect_gateway", owner.connect())
    monkeypatch.setenv("HERMES_KANBAN_BOARD", "test-board")
    monkeypatch.setenv("HERMES_KANBAN_TASK", "t1")
    monkeypatch.setenv("HERMES_KANBAN_RUN_ID", "1")
    monkeypatch.setenv("HERMES_KANBAN_CLAIM_LOCK", "lock-1")
    monkeypatch.setenv("HERMES_KANBAN_DB", str(_worker_env / "kanban.db"))

    from hermes_cli.quiet_single_query import KANBAN_WORKER_EXIT_TRAILER

    assert kanban_worker_client.main() == kanban_db.KANBAN_OWNER_LOST_EXIT_CODE == 74
    err = capsys.readouterr().err
    # 1.1.2 polls receipts every 1 s (not 0.2 s) to spare the owner loop, so the single drop is
    # already 1 s silent when the worker gives up.
    assert f"{kanban_db.KANBAN_OWNER_LOST_MARKER}: Kanban owner silent for 1s" in err
    assert "drops=1" in err and "silencio=1s" in err
    assert f"{KANBAN_WORKER_EXIT_TRAILER}74" in err
    assert "Traceback" not in err
    assert owner.calls.count("kanban.run") == 1
    assert os.environ.get("HERMES_KANBAN_TASK") is None