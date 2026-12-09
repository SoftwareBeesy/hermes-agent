"""Slash-created tasks respect wake opt-outs and existing delivery policies."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def reset_multiplex():
    from agent.secret_scope import set_multiplex_active

    set_multiplex_active(False)
    yield
    set_multiplex_active(False)


def _source():
    from gateway.config import Platform
    from gateway.session import SessionSource

    return SessionSource(platform=Platform.TELEGRAM, chat_id="chat1", chat_type="dm", user_id="u1")


def _write_config(home: Path, enabled: bool | None) -> None:
    from hermes_cli.config import atomic_config_write

    home.mkdir(parents=True, exist_ok=True)
    config = {} if enabled is None else {"kanban": {"auto_subscribe_on_create": enabled}}
    atomic_config_write(home / "config.yaml", config)


@pytest.mark.asyncio
async def test_slash_create_respects_profile_auto_subscribe_policy(tmp_path, monkeypatch):
    from agent import secret_scope
    from gateway.platforms.event import MessageEvent
    from gateway.run import GatewayRunner, _profile_runtime_scope
    from hermes_cli import kanban_db as kb, kanban_db_connect as kbc, kanban_db_notify as kbn

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "disabled"))
    monkeypatch.delenv("HERMES_KANBAN_DB", raising=False)
    homes = {}
    for name, setting in (("disabled", False), ("enabled", True), ("default", None)):
        home = tmp_path / name
        _write_config(home, setting)
        homes[name] = home

    runner = GatewayRunner.__new__(GatewayRunner)
    source = _source()
    # A -> B -> A proves the worker-thread config read follows the current
    # profile, even though the process environment stays pinned to A.
    secret_scope.set_multiplex_active(True)
    for index, name in enumerate(("disabled", "enabled", "disabled", "default")):
        with _profile_runtime_scope(homes[name]):
            event = MessageEvent(text=f'/kanban create "task-{index}" --assignee alice', source=source)
            reply = await runner._handle_kanban_command(event)
            with kbc.connect() as conn:
                task = next(task for task in kb.list_tasks(conn) if task.title == f"task-{index}")
                subs = kbn.list_notify_subs(conn, task.id)
            enabled = name != "disabled"
            assert bool(subs) is enabled
            assert ("subscribed" in reply.lower()) is enabled
            if not enabled:
                # The automatic opt-out must still allow an explicit passive
                # subscription, without turning it into an agent wake.
                event.text = f"/kanban notify-subscribe {task.id} --platform telegram --chat-id chat1"
                await runner._handle_kanban_command(event)
                with kbc.connect() as conn:
                    subs = kbn.list_notify_subs(conn, task.id)
                assert len(subs) == 1
                assert subs[0]["delivery_mode"] == "notify"


@pytest.mark.asyncio
async def test_idempotent_create_preserves_explicit_delivery_mode(tmp_path, monkeypatch):
    from gateway.platforms.event import MessageEvent
    from gateway.run import GatewayRunner, _profile_runtime_scope
    from hermes_cli import kanban_db as kb, kanban_db_connect as kbc, kanban_db_notify as kbn

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    home = tmp_path / "home"
    _write_config(home, True)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("HERMES_KANBAN_DB", raising=False)

    runner = GatewayRunner.__new__(GatewayRunner)
    source = _source()
    command = '/kanban create "idem" --assignee alice --idempotency-key K1'
    with _profile_runtime_scope(home):
        await runner._handle_kanban_command(MessageEvent(text=command, source=source))
        with kbc.connect() as conn:
            task = next(task for task in kb.list_tasks(conn) if task.title == "idem")
            assert kbn.list_notify_subs(conn, task.id)[0]["delivery_mode"] == "notify+wake"
            kbn.add_notify_sub(
                conn,
                task_id=task.id,
                platform="telegram",
                chat_id="chat1",
                delivery_mode="notify",
            )

        # Repeating the same create returns the existing task. The automatic
        # subscription check must not replace an explicitly passive policy.
        await runner._handle_kanban_command(MessageEvent(text=command, source=source))
        with kbc.connect() as conn:
            assert len([task for task in kb.list_tasks(conn) if task.title == "idem"]) == 1
            subs = kbn.list_notify_subs(conn, task.id)
            assert len(subs) == 1
            assert subs[0]["delivery_mode"] == "notify"


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["command", "subscription"])
async def test_unavailable_config_backend_does_not_stop_gateway(tmp_path, monkeypatch, phase):
    from gateway.platforms.event import MessageEvent
    from gateway.run import GatewayRunner, _profile_runtime_scope
    from hermes_cli import kanban_db as kb, kanban_db_connect as kbc, kanban_db_notify as kbn

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    home = tmp_path / "home"
    _write_config(home, True)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("HERMES_KANBAN_DB", raising=False)
    runner = GatewayRunner.__new__(GatewayRunner)
    source = _source()
    auto_subscribe = runner._kanban_auto_subscribe

    async def unavailable_during_subscription(event, task_id, board):
        # Change the real backend only after the real CLI has created the task.
        with monkeypatch.context() as backend:
            backend.setenv("HERMES_CONFIG_BACKEND", "unavailable_for_test")
            return await auto_subscribe(event, task_id, board)

    with _profile_runtime_scope(home):
        with monkeypatch.context() as backend:
            if phase == "command":
                backend.setenv("HERMES_CONFIG_BACKEND", "unavailable_for_test")
            else:
                backend.setattr(runner, "_kanban_auto_subscribe", unavailable_during_subscription)
            reply = await runner._handle_kanban_command(
                MessageEvent(text='/kanban create "survives" --assignee alice', source=source)
            )

        with kbc.connect() as conn:
            tasks = [task for task in kb.list_tasks(conn) if task.title == "survives"]
            assert bool(tasks) is (phase == "subscription")
            if tasks:
                assert not kbn.list_notify_subs(conn, tasks[0].id)
        assert ("Created" in reply) is (phase == "subscription")
        assert "subscribed" not in reply.lower()
        # Restoring the backend leaves the same owner able to serve the next command.
        follow_up = await runner._handle_kanban_command(MessageEvent(text="/kanban list", source=source))
        assert ("survives" in follow_up) is (phase == "subscription")


# ---------------------------------------------------------------------------
# Tool-created tasks: "self" is the default policy, legacy booleans keep working.
# ---------------------------------------------------------------------------

def _tool_home(tmp_path, monkeypatch, setting):
    from hermes_cli.config import atomic_config_write

    home = tmp_path / "tool-home"
    home.mkdir(parents=True, exist_ok=True)
    if setting is not None:
        atomic_config_write(home / "config.yaml", {"kanban": {"auto_subscribe_on_create": setting}})
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("HERMES_PROFILE", "alice")
    monkeypatch.delenv("HERMES_KANBAN_DB", raising=False)
    return home


def _run_tool_auto_subscribe(monkeypatch, assignee):
    from hermes_cli import kanban_db as kb, kanban_db_connect as kbc, kanban_db_notify as kbn
    from tools import kanban_tools as kt

    monkeypatch.setenv("HERMES_SESSION_PLATFORM", "telegram")
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "chat1")
    monkeypatch.setenv("HERMES_SESSION_CHAT_TYPE", "dm")
    monkeypatch.setenv("HERMES_SESSION_PROFILE", "alice")
    monkeypatch.delenv("HERMES_SESSION_KEY", raising=False)
    with kbc.connect() as conn:
        tid = kb.create_task(conn, title=f"tool-{assignee}", assignee=assignee)
        subscribed = kt._maybe_auto_subscribe(conn, tid)
        rows = kbn.list_notify_subs(conn, tid)
    return subscribed, rows


def test_default_config_auto_subscribe_is_self():
    from hermes_cli.config_defaults import DEFAULT_CONFIG

    assert DEFAULT_CONFIG["kanban"]["auto_subscribe_on_create"] == "self"


def test_raw_profile_does_not_subscribe_to_another_assignee(tmp_path, monkeypatch):
    _tool_home(tmp_path, monkeypatch, None)

    subscribed, rows = _run_tool_auto_subscribe(monkeypatch, "bob")

    assert subscribed is False
    assert rows == []


def test_raw_profile_subscribes_to_its_own_card(tmp_path, monkeypatch):
    _tool_home(tmp_path, monkeypatch, None)

    subscribed, rows = _run_tool_auto_subscribe(monkeypatch, "alice")

    assert subscribed is True
    assert len(rows) == 1


@pytest.mark.parametrize("setting", ["always", True])
def test_always_and_legacy_true_subscribe_any_assignee(tmp_path, monkeypatch, setting):
    _tool_home(tmp_path, monkeypatch, setting)

    subscribed, rows = _run_tool_auto_subscribe(monkeypatch, "bob")

    assert subscribed is True
    assert len(rows) == 1


def test_off_never_subscribes_even_to_its_own_card(tmp_path, monkeypatch):
    _tool_home(tmp_path, monkeypatch, "off")

    subscribed, rows = _run_tool_auto_subscribe(monkeypatch, "alice")

    assert subscribed is False
    assert rows == []
