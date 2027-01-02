"""``fail_closed`` on a ``pre_llm_call`` shell hook vetoes the whole turn before any inference (#PRELLMFC1).

The hook is wired through the real path — ``iter_configured_hooks`` → ``_make_callback`` →
the plugin manager's ``pre_llm_call`` list — so the manager's bounded callback path is exercised
too, not a mocked directive.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from agent import shell_hooks
from agent.shell_hooks.runner import _make_callback
from agent.shell_hooks.wire import _DEFAULT_BLOCK_MESSAGE
from agent.turn_context import PRE_LLM_BLOCK_EXIT_REASON
from persistence_assembly import open_persistence, profile_scope

pytestmark = pytest.mark.platforms("linux")


class _Provider(BaseHTTPRequestHandler):
    chat_requests: list = []

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
        if "messages" in req:
            type(self).chat_requests.append(req)
        if req.get("stream") is True:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for delta, finish in (({"role": "assistant", "content": "MODEL-ANSWER"}, None), ({}, "stop")):
                chunk = {"id": "m", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            return
        body = json.dumps({
            "id": "m", "usage": {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11},
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "MODEL-ANSWER"}, "finish_reason": "stop"}],
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a, **kw):
        pass


@pytest.fixture()
def provider_url():
    _Provider.chat_requests = []
    srv = HTTPServer(("127.0.0.1", 0), _Provider)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/v1"
    srv.shutdown()


@pytest.fixture()
def manager(tmp_path, monkeypatch):
    """The active plugin manager with its hook lists restored on teardown."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home"))
    shell_hooks.reset_for_tests()
    from hermes_cli.plugins import _delivery_manager

    active = _delivery_manager()
    saved = {event: list(cbs) for event, cbs in active._hooks.items()}
    yield active
    active._hooks.clear()
    active._hooks.update(saved)
    shell_hooks.reset_for_tests()


@pytest.fixture()
def store(tmp_path):
    persistence = open_persistence(profile_scope(home=tmp_path))
    yield persistence
    persistence.close()


def _agent(provider_url, store):
    from run_agent import AIAgent

    return AIAgent(
        api_key="test-key", base_url=provider_url, provider="openai-compat", model="test-model",
        max_iterations=4, enabled_toolsets=[], quiet_mode=True, skip_context_files=True,
        skip_memory=True, save_trajectories=False, platform="cli", session_db=store, persistence=store,
        session_id="s-block",
    )


def _run_turn(provider_url, store):
    return _agent(provider_url, store).run_conversation("look up the contact", conversation_history=[], task_id="t")


def _script(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text(body)
    path.chmod(0o755)
    return path


def _register(manager, tmp_path: Path, name: str, body: str, *,
              timeout: int | None = None, fail_closed: bool | None = None) -> Path:
    path = _script(tmp_path, name, body)
    entry: dict = {"command": str(path)}
    if timeout is not None:
        entry["timeout"] = timeout
    if fail_closed is not None:
        entry["fail_closed"] = fail_closed
    (spec,) = shell_hooks.iter_configured_hooks({"hooks": {"pre_llm_call": [entry]}})
    callback = _make_callback(spec)
    manager._hooks.setdefault("pre_llm_call", []).append(callback)
    return path


def _assert_vetoed(result, command: Path, reason: str) -> None:
    assert result["turn_exit_reason"] == PRE_LLM_BLOCK_EXIT_REASON
    assert _Provider.chat_requests == []
    message = result["final_response"]
    assert str(command) in message
    assert "failed closed" in message
    assert reason in message


def test_timeout_fail_closed_vetoes_the_turn(provider_url, manager, store, tmp_path):
    """(a) A hook that outlives its entry timeout vetoes the turn, no inference request."""
    command = _register(manager, tmp_path, "sleepy.sh", "#!/usr/bin/env bash\nsleep 5\n",
                        timeout=1, fail_closed=True)
    _assert_vetoed(_run_turn(provider_url, store), command, "timed out after 1s")


def test_nonzero_exit_without_directive_fail_closed_vetoes_the_turn(provider_url, manager, store, tmp_path):
    """(b) Exit 3 with no directive: the gate cannot tell allow from failure, so it vetoes."""
    command = _register(manager, tmp_path, "exit3.sh", "#!/usr/bin/env bash\nexit 3\n",
                        fail_closed=True)
    _assert_vetoed(_run_turn(provider_url, store), command, "hook exited 3 with no directive")


def test_context_hook_reaches_the_provider(provider_url, manager, store, tmp_path):
    """(c) A healthy hook injects its context into the one request the turn sends."""
    _register(manager, tmp_path, "context.sh",
              "#!/usr/bin/env bash\nprintf '{\"context\":\"FICHA-TESTE\"}\\n'\n",
              fail_closed=True)
    result = _run_turn(provider_url, store)
    assert result["turn_exit_reason"] != PRE_LLM_BLOCK_EXIT_REASON
    assert len(_Provider.chat_requests) == 1
    assert "FICHA-TESTE" in json.dumps(_Provider.chat_requests[0]["messages"])


def test_timeout_without_fail_closed_lets_the_turn_through(provider_url, manager, store, tmp_path):
    """(d) Same failing hook with fail_closed off: fail open, the turn reaches the provider."""
    _register(manager, tmp_path, "sleepy.sh", "#!/usr/bin/env bash\nsleep 5\n",
              timeout=1, fail_closed=False)
    result = _run_turn(provider_url, store)
    assert result["turn_exit_reason"] != PRE_LLM_BLOCK_EXIT_REASON
    assert _Provider.chat_requests


def test_exit_2_without_fail_closed_vetoes_the_turn(provider_url, manager, store, tmp_path):
    """(e) Exit code 2 is the pre_tool_call contract; on pre_llm_call it vetoes the turn."""
    _register(manager, tmp_path, "exit2.sh", "#!/usr/bin/env bash\nexit 2\n")
    result = _run_turn(provider_url, store)
    assert result["turn_exit_reason"] == PRE_LLM_BLOCK_EXIT_REASON
    assert _Provider.chat_requests == []
    assert result["final_response"] == _DEFAULT_BLOCK_MESSAGE
