"""Per-command systemd scopes with a 4 GiB cap (CMDSCOPE1).

Covers the shared predicate/argv builder plus both spawn paths and the kill /
result-inspection seams. Live cgroup behaviour is exercised in the run evidence,
not here. Also pins the reconcile drain-branch contract: the memory-cap notice
is written before the reader publishes the completion.
"""

import logging
import os
import subprocess
import threading

import pytest

from tools import process_registry
from tools.environments.local import LocalEnvironment, _secret_fd_token
from tools.environments.local_secret_handoff import SecretHandoff
from tools.process_registry import ProcessRegistry, ProcessSession

try:  # absent on the base this feature is proven red against
    from tools import command_scope
except ImportError:  # pragma: no cover - base run only
    command_scope = None

pytestmark = pytest.mark.platforms("linux")

GATEWAY_CGROUP = (
    "/user.slice/user-1000.slice/user@1000.service/app.slice/hermes-gateway.service"
)


@pytest.fixture(autouse=True)
def _fresh_caches(monkeypatch):
    if command_scope is not None:
        command_scope.reset_cache()
    monkeypatch.setattr(process_registry, "_SYSTEMD_SCOPE_AVAILABLE", False)
    yield
    if command_scope is not None:
        command_scope.reset_cache()


def _session(sid="proc_cmdscope", command="echo hello") -> ProcessSession:
    return ProcessSession(id=sid, command=command, task_id="t1")


def _scope_ready(
    monkeypatch, *, in_gateway=True, available=True, gateway_unit=None, predicate=True
):
    if command_scope is not None and predicate:
        monkeypatch.setattr(command_scope, "in_gateway_cgroup", lambda: in_gateway)
    monkeypatch.setattr(
        process_registry, "_systemd_run_user_scope_available", lambda: available
    )
    monkeypatch.setattr(
        "shutil.which", lambda name: f"/usr/bin/{name}" if name == "systemd-run" else None
    )
    if gateway_unit is not None and command_scope is not None:
        monkeypatch.setattr(command_scope, "gateway_unit_name", lambda: gateway_unit)


def _properties(argv):
    return [value[len("--property="):] for value in argv if value.startswith("--property=")]


def _unit_arg(argv):
    unit = next(value.split("=", 1)[1] for value in argv if value.startswith("--unit="))
    return unit


# --- predicate --------------------------------------------------------------

def test_managed_worker_scope_when_cgroup_matches_gateway(monkeypatch):
    """A bot worker is not the gateway PID owner (so the self-kill guard is False)
    but it shares the gateway cgroup: it must still get its own capped scope."""
    gateway_pid = os.getpid() + 4242
    monkeypatch.setenv("_HERMES_GATEWAY", "1")
    monkeypatch.setattr(
        "gateway.status.get_running_pid", lambda *, cleanup_stale=False: gateway_pid
    )
    if command_scope is not None:
        monkeypatch.setattr(
            command_scope,
            "_cgroup_path",
            lambda pid: GATEWAY_CGROUP if pid in (os.getpid(), gateway_pid) else None,
        )
    monkeypatch.setattr(
        "gateway.restart.is_supervised_gateway_launch", lambda: False
    )
    _scope_ready(monkeypatch, predicate=False)
    monkeypatch.setattr("tools.process_registry._find_shell", lambda: "/bin/bash")

    if command_scope is not None:
        assert command_scope.in_gateway_cgroup() is True

    registry = ProcessRegistry()
    session = _session()
    argv = registry._scope_argv(session, "echo hello", session.id, "Local")

    unit = f"hermes-cmd-{session.id}-1.scope"
    assert argv == [
        "/usr/bin/systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--expand-environment=no",
        f"--unit={unit}",
        "--property=MemoryAccounting=yes",
        "--property=MemoryMax=4294967296",
        "--property=MemorySwapMax=0",
        "--property=BindsTo=hermes-gateway.service",
        "--property=After=hermes-gateway.service",
        "--",
        "/bin/bash",
        "-lic",
        "set +m; echo hello",
    ], argv
    assert session.systemd_unit == unit


def test_predicate_covers_descendant_cgroup(monkeypatch):
    """The real case is a managed worker one level below the gateway unit in the cgroup,
    e.g. ``hermes-gateway.service/worker-7``; a sibling name is not a descendant."""
    gateway_pid = os.getpid() + 4242
    descendant = GATEWAY_CGROUP + "/worker-7"
    monkeypatch.setattr(
        "gateway.status.get_running_pid", lambda *, cleanup_stale=False: gateway_pid
    )
    monkeypatch.setattr(
        command_scope,
        "_cgroup_path",
        lambda pid: descendant if pid == os.getpid()
        else GATEWAY_CGROUP if pid == gateway_pid else None,
    )
    assert command_scope.in_gateway_cgroup() is True

    neighbour = GATEWAY_CGROUP + "-other"
    monkeypatch.setattr(
        command_scope,
        "_cgroup_path",
        lambda pid: neighbour if pid == os.getpid()
        else GATEWAY_CGROUP if pid == gateway_pid else None,
    )
    command_scope.reset_cache()
    assert command_scope.in_gateway_cgroup() is False


def test_outside_gateway_cgroup_not_wrapped(monkeypatch):
    _scope_ready(monkeypatch, in_gateway=False)
    monkeypatch.setattr("tools.process_registry._find_shell", lambda: "/bin/bash")

    registry = ProcessRegistry()
    session = _session()
    argv = registry._scope_argv(session, "echo hello", session.id, "Local")

    assert argv == ["/bin/bash", "-lic", "set +m; echo hello"]
    assert session.systemd_unit == ""


def test_switch_off_disables_scope(monkeypatch, caplog):
    from hermes_constants import get_hermes_home

    command_scope.reset_cache()
    (get_hermes_home() / "config.yaml").write_text(
        "terminal:\n  command_scope: off\n", encoding="utf-8"
    )
    _scope_ready(monkeypatch)
    monkeypatch.setattr("tools.process_registry._find_shell", lambda: "/bin/bash")

    registry = ProcessRegistry()
    session = _session()
    with caplog.at_level(logging.WARNING):
        argv = registry._scope_argv(session, "echo hello", session.id, "Local")

    assert argv == ["/bin/bash", "-lic", "set +m; echo hello"]
    assert session.systemd_unit == ""
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_missing_systemd_run_falls_back_once(monkeypatch, caplog):
    _scope_ready(monkeypatch, available=False)
    monkeypatch.setattr("tools.process_registry._find_shell", lambda: "/bin/bash")

    registry = ProcessRegistry()
    with caplog.at_level(logging.WARNING):
        first = registry._scope_argv(_session("proc_a"), "true", "proc_a", "Local")
        second = registry._scope_argv(_session("proc_b"), "true", "proc_b", "Local")

    today = ["/bin/bash", "-lic", "set +m; true"]
    assert first == today
    assert second == today
    warnings = [r for r in caplog.records if "Per-command memory scopes are unavailable" in r.message]
    assert len(warnings) == 1, [r.message for r in caplog.records]


def test_argv_limits_and_bindsto(monkeypatch):
    _scope_ready(monkeypatch, gateway_unit="hermes-gateway.service")

    scoped = command_scope.prepare_command_scope(["/bin/bash", "-c", "true"], "sess")

    assert scoped.unit == "hermes-cmd-sess-1.scope"
    argv = scoped.argv
    props = _properties(argv)
    assert "MemoryAccounting=yes" in props
    assert "MemoryMax=4294967296" in props
    assert "MemorySwapMax=0" in props
    assert "BindsTo=hermes-gateway.service" in props
    assert "After=hermes-gateway.service" in props
    assert not any(p.startswith("MemoryMax=1") for p in props)
    assert "--collect" not in argv
    assert "--slice" not in argv
    assert not any(a.startswith("--slice") for a in argv)
    assert argv[argv.index("--") + 1:] == ["/bin/bash", "-c", "true"]


def test_unit_names_are_sanitized_unique_and_bounded(monkeypatch):
    _scope_ready(monkeypatch)

    first = command_scope.prepare_command_scope(["true"], "weird/name with spaces")
    second = command_scope.prepare_command_scope(["true"], "weird/name with spaces")
    long = command_scope.prepare_command_scope(["true"], "x" * 400)

    assert first.unit != second.unit
    assert first.unit.startswith("hermes-cmd-weird-name-with-spaces-")
    assert all(ch.isalnum() or ch in "_.-" for ch in first.unit)
    assert first.unit.endswith(".scope")
    assert len(long.unit) <= 255


# --- foreground -------------------------------------------------------------

def test_foreground_wrap_preserves_fds_and_session(monkeypatch, tmp_path):
    _scope_ready(monkeypatch)
    captured = {}

    class FakeProc:
        pid = 4321
        _hermes_stdin_thread = None

    def fake_popen(argv, **kwargs):
        captured["argv"] = list(argv)
        captured["kwargs"] = kwargs
        return FakeProc()

    monkeypatch.setattr("subprocess.Popen", fake_popen)
    monkeypatch.setattr("tools.environments.local.own_process_groups", lambda pgids: None)
    monkeypatch.setattr(
        "gateway.status.get_process_start_time", lambda pid: 123.0
    )

    env = LocalEnvironment.__new__(LocalEnvironment)
    env.cwd = str(tmp_path)
    env.env = {}
    env._snapshot_path = str(tmp_path / "snapshot.sh")
    env._session_id = "foreground"
    env._secret_handoff = SecretHandoff()
    env._snapshot_excluded_passthrough_names = lambda: ()

    token = _secret_fd_token("foreground")
    env._run_bash(f"echo {token}")

    argv = captured["argv"]
    kwargs = captured["kwargs"]
    assert argv[0] == "/usr/bin/systemd-run", argv
    assert _unit_arg(argv).startswith("hermes-cmd-foreground-")
    assert argv[argv.index("--") + 1].endswith("/bash")
    assert kwargs["start_new_session"] is True
    assert kwargs["pass_fds"], kwargs
    secret_fd = int(argv[argv.index("-c") + 1].split()[-1])
    assert secret_fd in kwargs["pass_fds"]
    assert kwargs["stdin"] is subprocess.DEVNULL


def test_foreground_unit_name_is_unique_per_session(monkeypatch, tmp_path):
    """Bare foreground objects fall back to a per-instance token, not the PID: two spawns
    with the same (simulated) PID but different sessions must not share a unit name."""
    _scope_ready(monkeypatch)
    monkeypatch.setattr("tools.environments.local.own_process_groups", lambda pgids: None)
    monkeypatch.setattr("gateway.status.get_process_start_time", lambda pid: 123.0)
    monkeypatch.setattr("os.getpid", lambda: 4242)

    units = []
    for _ in range(2):
        # Reset the per-process counter: simulates a fresh process (restart) where the
        # counter restarts at 1 as well, so only a per-session suffix keeps names apart.
        command_scope.reset_cache()
        captured = {}

        class FakeProc:
            pid = 4242
            _hermes_stdin_thread = None

        def fake_popen(argv, **kwargs):
            captured["argv"] = list(argv)
            return FakeProc()

        monkeypatch.setattr("subprocess.Popen", fake_popen)
        env = LocalEnvironment.__new__(LocalEnvironment)
        env.cwd = str(tmp_path)
        env.env = {}
        env._snapshot_path = str(tmp_path / "snapshot.sh")
        env._secret_handoff = SecretHandoff()
        env._snapshot_excluded_passthrough_names = lambda: ()

        env._run_bash("echo hello")
        units.append(_unit_arg(captured["argv"]))

    assert units[0] != units[1], units


# --- result fidelity --------------------------------------------------------

def test_wait_for_process_reports_memory_kill(monkeypatch):
    unit = "hermes-cmd-oom-1.scope"
    monkeypatch.setattr(
        command_scope,
        "scope_result",
        lambda name: {"Result": "oom-kill", "MemoryPeak": "4294967296"} if name == unit else {},
    )
    resets = []
    monkeypatch.setattr(command_scope, "reset_failed", resets.append)

    env = LocalEnvironment.__new__(LocalEnvironment)
    proc = subprocess.Popen(["/bin/sh", "-c", "exit 137"])
    proc._hermes_command_scope_unit = unit

    result = env._wait_for_process(proc, timeout=10)

    assert result["returncode"] == 137
    assert command_scope.MEMORY_KILL_NOTICE.format(unit=unit) in result["output"]
    assert resets == [unit]


def test_wait_for_process_skips_systemd_on_clean_exit(monkeypatch):
    calls = []
    monkeypatch.setattr(command_scope, "scope_result", lambda name: calls.append(name) or {})

    env = LocalEnvironment.__new__(LocalEnvironment)
    proc = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
    proc._hermes_command_scope_unit = "hermes-cmd-clean-1.scope"

    result = env._wait_for_process(proc, timeout=10)

    assert result["returncode"] == 0
    assert calls == []


def test_kill_path_stops_scope(monkeypatch):
    stopped = []
    monkeypatch.setattr(
        "tools.process_registry._stop_systemd_unit",
        lambda unit: stopped.append(unit) or True,
    )
    monkeypatch.setattr(
        "tools.environments.local._kill_process_group_posix", lambda proc: None
    )

    env = LocalEnvironment.__new__(LocalEnvironment)
    proc = type("Proc", (), {"pid": 4242})()
    proc._hermes_command_scope_unit = "hermes-cmd-kill-1.scope"

    env._kill_process(proc)

    assert stopped == ["hermes-cmd-kill-1.scope"]


def test_force_kill_path_stops_scope(monkeypatch):
    stopped = []
    monkeypatch.setattr(
        "tools.process_registry._stop_systemd_unit",
        lambda unit: stopped.append(unit) or True,
    )

    env = LocalEnvironment.__new__(LocalEnvironment)
    proc = type("Proc", (), {"pid": 4242})()
    proc._hermes_command_scope_unit = "hermes-cmd-force-1.scope"
    proc.kill = lambda: None

    env._force_kill_process(proc)

    assert stopped == ["hermes-cmd-force-1.scope"]


# --- background (ProcessRegistry) -------------------------------------------

def _fake_systemctl(monkeypatch, show_props: str):
    calls = []

    def fake(args, timeout=3.0):
        calls.append(list(args))
        if args and args[0] == "show":
            return subprocess.CompletedProcess(args, 0, show_props, "")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(command_scope, "_run_systemctl", fake)
    return calls


def test_background_scope_oom_notice_lands_in_buffer(monkeypatch):
    unit = "hermes-cmd-proc_x-1.scope"
    calls = _fake_systemctl(monkeypatch, "Result=oom-kill\nMemoryPeak=4294967296\n")

    registry = ProcessRegistry()
    moved = []
    monkeypatch.setattr(
        registry, "_move_to_finished", lambda s: moved.append(s.output_buffer) or True
    )
    session = ProcessSession(id="proc_x", command="true", systemd_unit=unit)
    session.append_output("still working\n")

    recorded = registry._finish_exited(session, 137)

    notice = command_scope.MEMORY_KILL_NOTICE.format(unit=unit)
    assert recorded is True
    assert session.exit_code == 137
    assert notice in session.output_buffer
    assert notice in moved[0]
    assert calls[0][0] == "show"


def test_background_clean_exit_skips_systemd(monkeypatch):
    calls = _fake_systemctl(monkeypatch, "")

    registry = ProcessRegistry()
    monkeypatch.setattr(registry, "_move_to_finished", lambda s: True)
    session = ProcessSession(
        id="proc_clean", command="true", systemd_unit="hermes-cmd-proc_clean-1.scope"
    )
    session.append_output("clean output\n")

    recorded = registry._finish_exited(session, 0)

    assert recorded is True
    assert session.exit_code == 0
    assert calls == []
    assert session.output_buffer == "clean output\n"


def test_background_scope_failed_unit_is_reset(monkeypatch):
    unit = "hermes-cmd-proc_failed-1.scope"
    calls = _fake_systemctl(monkeypatch, "Result=failed\nMemoryPeak=0\n")

    registry = ProcessRegistry()
    monkeypatch.setattr(registry, "_move_to_finished", lambda s: True)
    session = ProcessSession(id="proc_failed", command="true", systemd_unit=unit)
    session.append_output("failed output\n")

    recorded = registry._finish_exited(session, 1)

    notice = command_scope.MEMORY_KILL_NOTICE.format(unit=unit)
    resets = [c for c in calls if c and c[0] == "reset-failed"]
    assert recorded is True
    assert resets == [["reset-failed", unit]]
    assert notice not in session.output_buffer
    assert session.output_buffer == "failed output\n"


def test_reconciled_exit_annotates_memory_kill(monkeypatch):
    """The orphaned-pipe reconcile path must produce the same result as the reader path:
    the memory-cap notice in the buffer before the completion snapshot, and reset-failed."""
    unit = "hermes-cmd-proc_oom-1.scope"
    calls = _fake_systemctl(monkeypatch, "Result=oom-kill\nMemoryPeak=4294967296\n")

    registry = ProcessRegistry()
    moved = []
    monkeypatch.setattr(
        registry, "_move_to_finished",
        lambda s: moved.append(process_registry._completion_output(s)["output"]) or True,
    )
    proc = subprocess.Popen(["/bin/sh", "-c", "exit 137"])
    proc.wait(timeout=10)
    session = ProcessSession(id="proc_oom", command="true", systemd_unit=unit)
    session.process = proc
    session.pid = proc.pid
    session.append_output("still working\n")
    registry._running[session.id] = session

    assert session.exited is False  # reader never published (orphaned pipe)
    registry._reconcile_local_exit(session)

    notice = command_scope.MEMORY_KILL_NOTICE.format(unit=unit)
    assert session.exit_code == 137
    assert notice in session.output_buffer
    assert moved and notice in moved[0], moved
    assert [c for c in calls if c and c[0] == "reset-failed"] == [["reset-failed", unit]]


class _ReconcileChild:
    pid = 4242

    def __init__(self, rc):
        self._rc = rc

    def poll(self):
        return self._rc


class _LiveReaderStub:
    def is_alive(self):
        return True


def _drain_branch_session(monkeypatch, registry, *, sid, unit, rc=137):
    monkeypatch.setattr(process_registry, "_READER_FINAL_DRAIN_WAIT_SECONDS", 0)
    session = ProcessSession(id=sid, command="true", systemd_unit=unit)
    session.process = _ReconcileChild(rc)
    session.pid = session.process.pid
    session._reader_selectable = True
    session._reader_thread = _LiveReaderStub()
    session._completion_event = threading.Event()
    session.append_output("still working\n")
    registry._running[session.id] = session
    return session


def test_reconciled_exit_drain_branch_annotates_memory_kill_before_publish(monkeypatch):
    """A live, selectable reader with an expired drain budget records the exit and
    puts the memory-cap notice in the buffer without publishing completion yet."""
    unit = "hermes-cmd-proc_drain_oom-1.scope"
    calls = _fake_systemctl(monkeypatch, "Result=oom-kill\nMemoryPeak=4294967296\n")

    registry = ProcessRegistry()
    published = []
    monkeypatch.setattr(
        registry, "_move_to_finished",
        lambda s: published.append("move") or True,
    )
    monkeypatch.setattr(
        registry, "_finish_exited",
        lambda *a, **k: published.append("finish") or True,
    )
    session = _drain_branch_session(monkeypatch, registry, sid="proc_drain_oom", unit=unit)

    assert session.exited is False
    registry._reconcile_local_exit(session)

    notice = command_scope.MEMORY_KILL_NOTICE.format(unit=unit)
    assert session.exited is True
    assert session.exit_code == 137
    assert session.output_buffer.count(notice) == 1
    assert published == []
    assert [c for c in calls if c and c[0] == "show" and c[1] == unit]
    assert [c for c in calls if c and c[0] == "reset-failed"] == [["reset-failed", unit]]


def test_reconciled_exit_drain_branch_clean_scope_adds_no_notice(monkeypatch):
    """The same drain branch leaves the buffer untouched when the scope result is a
    clean success, so the notice assertion above cannot pass unconditionally."""
    unit = "hermes-cmd-proc_drain_ok-1.scope"
    calls = _fake_systemctl(monkeypatch, "Result=success\n")

    registry = ProcessRegistry()
    published = []
    monkeypatch.setattr(
        registry, "_move_to_finished",
        lambda s: published.append("move") or True,
    )
    monkeypatch.setattr(
        registry, "_finish_exited",
        lambda *a, **k: published.append("finish") or True,
    )
    session = _drain_branch_session(monkeypatch, registry, sid="proc_drain_ok", unit=unit)

    assert session.exited is False
    registry._reconcile_local_exit(session)

    notice = command_scope.MEMORY_KILL_NOTICE.format(unit=unit)
    assert session.exited is True
    assert session.exit_code == 137
    assert notice not in session.output_buffer
    assert session.output_buffer == "still working\n"
    assert published == []
    assert [c for c in calls if c and c[0] == "show" and c[1] == unit]
    assert [c for c in calls if c and c[0] == "reset-failed"] == []
