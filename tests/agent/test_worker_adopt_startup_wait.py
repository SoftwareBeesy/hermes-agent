"""A managed worker waits for its owner instead of dying on a single busy ``worker.adopt``.

The adoption link is opened before the request is written: a transient discovery, ticket or dial
failure is retried with a fresh single-use ticket until the startup budget ends. Once the request
has been sent, a dropped owner is never replayed. The final ``owner_unavailable`` names the real
verdict, the attempt count and the seconds spent.
"""
import json
import os
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.platforms("linux")


class _Owner:
    """A real loopback WebSocket owner plus a monkeypatched discovery/ticket boundary."""

    def __init__(self, server, endpoint):
        self.server = server
        self.endpoint = endpoint
        self.connections = 0
        self.tickets = []
        self.requests = []
        self.discover_calls = 0
        self.discover_failures = []
        self.ticket_failures = []
        self.adopt_error = None
        self.drop = None
        self.closed = threading.Event()

    def discover(self, home, timeout):
        self.discover_calls += 1
        if self.discover_failures:
            failure = self.discover_failures.pop(0)
            if failure is not None:
                raise failure
        return SimpleNamespace(state="ready", endpoint=self.endpoint, reason_code=None)


@pytest.fixture
def owner(monkeypatch, tmp_path):
    from websockets.sync.server import serve
    from hermes_cli import gateway_client, gateway_runtime
    import hermes_cli.gateway_runtime_discovery as discovery

    state = _Owner(None, None)

    def handler(ws):
        state.connections += 1
        for raw in ws:
            request = json.loads(raw)
            state.requests.append(request["method"])
            if state.drop == "before_reply":
                break
            if state.adopt_error is not None:
                ws.send(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                                    "error": {"code": -32000, "message": state.adopt_error}}))
                continue
            ws.send(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                                "result": {"n": len(state.requests), "owner_epoch": 1}}))
        state.drop = None
        ws.close()
        state.closed.set()

    def ticket(home, endpoint, purpose):
        assert purpose == "worker-adoption"
        state.tickets.append(f"ticket-{len(state.tickets) + 1}")
        if state.ticket_failures:
            failure = state.ticket_failures.pop(0)
            if failure is not None:
                raise failure
        return state.tickets[-1]

    with serve(handler, "127.0.0.1", 0, subprotocols=["hermes-gateway-v1"]) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        state.server = server
        state.endpoint = SimpleNamespace(api_origin=f"http://127.0.0.1:{server.socket.getsockname()[1]}",
                                         control_home=None)
        monkeypatch.setattr(gateway_runtime, "discover_gateway_endpoint",
                            lambda home, timeout: state.discover(home, timeout))
        monkeypatch.setattr(discovery, "query_identify", lambda home, timeout: {"pid": -1})
        monkeypatch.setattr(gateway_client, "_session_ticket", ticket)
        try:
            yield state
        finally:
            server.shutdown()


@pytest.fixture(autouse=True)
def fast_backoff(monkeypatch):
    import agent.runtime_session_store as store
    monkeypatch.setattr(store, "_WORKER_ADOPT_RETRY_BASE_S", 0.01, raising=False)
    monkeypatch.setattr(store, "_WORKER_ADOPT_RETRY_MAX_S", 0.02, raising=False)


def test_transient_discovery_and_dial_failures_retry_with_fresh_tickets(owner, tmp_path, monkeypatch):
    """Two discoveries fail, then two freshly minted tickets are lost to a refused dial."""
    import agent.runtime_session_store as store
    from agent.runtime_session_store import WorkerRPC

    monkeypatch.setattr(store, "_WORKER_ADOPT_OPEN_BUDGET_S", 5.0)
    owner.discover_failures = [TimeoutError(), TimeoutError()]
    owner.ticket_failures = [ConnectionRefusedError(), ConnectionRefusedError()]
    rpc = WorkerRPC(tmp_path)
    assert rpc("worker.adopt", session_id="s")["n"] == 1
    assert owner.requests == ["worker.adopt"]
    assert len(owner.tickets) == 3
    assert len(set(owner.tickets)) == 3
    assert owner.discover_calls == 5


def test_eagain_while_minting_the_ticket_retries_and_adopts(owner, tmp_path):
    from agent.runtime_session_store import WorkerRPC

    owner.ticket_failures = [BlockingIOError(11, "resource temporarily unavailable")]
    rpc = WorkerRPC(tmp_path)
    assert rpc("worker.adopt", session_id="s")["n"] == 1
    assert owner.requests == ["worker.adopt"]
    assert len(owner.tickets) == 2


@pytest.mark.parametrize("failure,reason", [("discovery", "authorization"),
                                            ("discovery", "profile_parked"),
                                            ("owner_error", "profile_parked")])
def test_permanent_failure_does_not_wait(failure, reason, owner, tmp_path):
    from agent.runtime_session_store import WorkerPersistenceError, WorkerRPC

    if failure == "owner_error":
        owner.adopt_error = reason
    else:
        owner.discover = lambda home, timeout: _permanent(owner, reason)
    rpc = WorkerRPC(tmp_path)
    started = time.monotonic()
    with pytest.raises(WorkerPersistenceError, match=reason):
        rpc("worker.adopt", session_id="s")
    assert time.monotonic() - started < 1.0
    assert owner.requests == (["worker.adopt"] if failure == "owner_error" else [])
    assert owner.discover_calls == 1


def _permanent(owner, reason):
    owner.discover_calls += 1
    return SimpleNamespace(state="inaccessible", endpoint=None, reason_code=reason)


def test_absent_owner_exhausts_the_budget_and_names_the_verdict(owner, tmp_path, monkeypatch):
    import agent.runtime_session_store as store
    from agent.runtime_session_store import WorkerPersistenceError, WorkerRPC

    monkeypatch.setattr(store, "_WORKER_ADOPT_OPEN_BUDGET_S", 1.0)
    owner.discover = lambda home, timeout: _absent(owner)
    rpc = WorkerRPC(tmp_path)
    started = time.monotonic()
    with pytest.raises(WorkerPersistenceError, match="owner_unavailable") as caught:
        rpc("worker.adopt", session_id="s")
    elapsed = time.monotonic() - started
    error = caught.value
    assert "state=absent" in str(error)
    assert "reason_code=none" in str(error)
    assert "attempts=" in str(error) and "elapsed_s=" in str(error)
    assert error.state == "absent" and error.reason_code is None
    assert error.attempts > 1
    assert 1.0 <= error.elapsed_s <= 1.3
    assert elapsed < 1.3
    assert owner.discover_calls == error.attempts


def _absent(owner):
    owner.discover_calls += 1
    return SimpleNamespace(state="absent", endpoint=None, reason_code=None)


def test_owner_drop_after_the_request_is_not_resent(owner, tmp_path):
    from websockets.exceptions import ConnectionClosed
    from agent.runtime_session_store import WorkerRPC

    owner.drop = "before_reply"
    rpc = WorkerRPC(tmp_path)
    with pytest.raises(ConnectionClosed):
        rpc("worker.adopt", session_id="s")
    assert owner.requests == ["worker.adopt"]
    assert owner.discover_calls == 1
    assert len(owner.tickets) == 1


def test_stop_during_the_wait_ends_it_immediately(owner, tmp_path):
    from agent.runtime_session_store import WorkerPersistenceError, WorkerRPC

    stopped = threading.Event()

    def discover(home, timeout):
        owner.discover_calls += 1
        stopped.set()
        raise TimeoutError()

    owner.discover = discover
    rpc = WorkerRPC(tmp_path)
    rpc.should_stop = stopped.is_set
    started = time.monotonic()
    with pytest.raises(WorkerPersistenceError, match="worker_stopped") as caught:
        rpc("worker.adopt", session_id="s")
    assert time.monotonic() - started < 3.0
    assert caught.value.reason_code == "worker_stopped"
    assert caught.value.attempts == 1
    assert owner.discover_calls == 1


def test_persist_does_not_inherit_the_adoption_retry_budget(owner, tmp_path):
    from agent.runtime_session_store import WorkerPersistenceError, WorkerRPC

    owner.discover = lambda home, timeout: _absent(owner)
    rpc = WorkerRPC(tmp_path)
    started = time.monotonic()
    with pytest.raises(WorkerPersistenceError, match="owner_unavailable"):
        rpc("worker.persist", batch=[])
    assert time.monotonic() - started < 1.0
    assert owner.discover_calls == 1
    assert owner.requests == []
    assert owner.tickets == []


def test_card_rehearsal_real_control_socket_closed_for_15s_then_adopts(monkeypatch):
    """Card rehearsal: a real local control socket stays closed for 15 s during adoption and then
    answers. The task adopts without the ``retained by owner`` signature. 15 s are real and the
    budget is not shortened; this never touches the live gateway on this machine."""
    import shutil
    import tempfile
    from websockets.sync.server import serve
    import agent.runtime_session_store as store
    from agent.runtime_session_store import WorkerRPC

    monkeypatch.setattr(store, "_WORKER_ADOPT_RETRY_BASE_S", 0.25, raising=False)
    monkeypatch.setattr(store, "_WORKER_ADOPT_RETRY_MAX_S", 1.0, raising=False)
    work = Path(tempfile.mkdtemp(prefix="adoptretry1-"))
    home = work / "p"
    home.mkdir(mode=0o700)
    socket_path = home / "gateway.sock"
    owner_seen = threading.Event()
    control_box = {"server": None}

    def handler(ws):
        for raw in ws:
            request = json.loads(raw)
            assert request["method"] == "worker.adopt"
            owner_seen.set()
            ws.send(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                                "result": {"owner_epoch": 1, "adopted": True}}))

    try:
        with serve(handler, "127.0.0.1", 0, subprotocols=["hermes-gateway-v1"]) as websocket_server:
            threading.Thread(target=websocket_server.serve_forever, daemon=True).start()
            port = websocket_server.socket.getsockname()[1]
            identity = {"runtime_protocol": 1, "state": "ready", "instance_id": "instance-1",
                        "served_profiles": [{"home": str(home), "profile_id": str(home)}],
                        "capabilities": ["session-authority-v1"], "authority_epoch": 1,
                        "api_origin": f"http://127.0.0.1:{port}", "supervisor": "none"}

            def answer(conn):
                with conn:
                    data = b""
                    while b"\n" not in data:
                        chunk = conn.recv(4096)
                        if not chunk:
                            return
                        data += chunk
                    request = json.loads(data.split(b"\n", 1)[0])
                    if request["verb"] == "identify":
                        result = identity
                    else:
                        result = {"profile_id": str(home), "instance_id": "instance-1",
                                  "runtime_protocol": 1, "ticket": "rehearsal-ticket"}
                    conn.sendall(json.dumps({"ok": True, "protocol": 1, "id": 1,
                                             "result": result}).encode() + b"\n")

            def accept_loop(control):
                while True:
                    try:
                        conn, _ = control.accept()
                    except OSError:
                        return
                    threading.Thread(target=answer, args=(conn,), daemon=True).start()

            def open_control():
                control = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                control.bind(str(socket_path))
                os.chmod(socket_path, 0o600)
                control.listen()
                control_box["server"] = control
                threading.Thread(target=accept_loop, args=(control,), daemon=True).start()

            timer = threading.Timer(15.0, open_control)
            timer.daemon = True
            timer.start()
            try:
                rpc = WorkerRPC(home)
                started = time.monotonic()
                adopted = rpc("worker.adopt", session_id="s")
                elapsed = time.monotonic() - started
            finally:
                timer.cancel()
                control = control_box["server"]
                if control is not None:
                    control.close()
                websocket_server.shutdown()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    assert adopted == {"owner_epoch": 1, "adopted": True}
    assert owner_seen.wait(5)
    assert elapsed >= 15.0
    assert elapsed < 60.0