"""Per-command transient systemd scopes with a hard memory cap (CMDSCOPE1).

The gateway and the bot worker processes it spawns share the
``hermes-gateway.service`` cgroup, so an OOM in one terminal command makes the
kernel pick that whole cgroup: with ``OOMPolicy=stop`` one runaway command takes
the gateway and every bot down. Every terminal command that runs *inside* the
gateway cgroup (foreground and background) is therefore wrapped in its own
transient ``systemd-run --user --scope`` unit with ``MemoryMax=4 GiB`` and no
swap, so systemd kills only the command.

This module owns the shared decision and argv:

* :func:`in_gateway_cgroup` — the predicate. It compares ``/proc/self/cgroup``
  with the gateway process cgroup (equality or descendant), falling back to the
  cgroup unit name when the gateway PID is unreadable. Deliberately separate
  from ``process_registry._is_supervised_gateway_process`` (which requires PID
  ownership and guards self-kill paths).
* :func:`prepare_command_scope` — config switch + availability + argv wrapper
  for both the foreground (``LocalEnvironment._run_bash``) and background
  (``ProcessRegistry._scope_argv``) spawn paths.
* :func:`annotate_memory_kill` — post-exit ``systemctl show`` probe that turns a
  bare ``137`` into an explicit "killed by its own memory cap" line.

Never raises: every probe is best-effort and its failure only falls back to the
unscoped behaviour of today.
"""

from __future__ import annotations

import logging
import os
import platform
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

logger = logging.getLogger(__name__)

_IS_LINUX = platform.system() == "Linux"

#: Hard per-command memory cap (4 GiB) and no swap: without ``MemorySwapMax=0``
#: the kernel shuffles the working set to swap and the process survives past the
#: cap (measured: swap free let a process pass a 200 MiB cap with rc=0).
MEMORY_MAX_BYTES = 4294967296

UNIT_PREFIX = "hermes-cmd-"
_UNIT_SUFFIX = ".scope"
_MAX_UNIT_LEN = 255
_UNIT_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]")

MEMORY_KILL_NOTICE = (
    "command killed by its own memory cap (4.0 GiB, no swap); the rest of the "
    "system kept running. Scope: {unit}. Split the command or shrink its "
    "working set."
)

_lock = threading.RLock()
_in_gateway_cgroup: Optional[bool] = None
_switch_warned = False
_unavailable_warned = False
_unit_counter = 0


@dataclass(frozen=True)
class ScopedCommand:
    """The argv to spawn and the transient unit that now owns it (``None`` = unscoped)."""

    argv: list[str]
    unit: Optional[str]


def reset_cache() -> None:
    """Drop the per-process caches (tests and profile switches). Not a public knob."""
    global _in_gateway_cgroup, _switch_warned, _unavailable_warned, _unit_counter
    with _lock:
        _in_gateway_cgroup = None
        _switch_warned = False
        _unavailable_warned = False
        _unit_counter = 0


# --- cgroup predicate -------------------------------------------------------

def _cgroup_path(pid: int) -> Optional[str]:
    """Cgroup v2 path of *pid* (``0::/user.slice/...``); v1 falls back to the
    ``name=systemd`` hierarchy. ``None`` when unreadable."""
    try:
        text = Path(f"/proc/{pid}/cgroup").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    fallback = None
    for line in text.splitlines():
        parts = line.split(":", 2)
        if len(parts) != 3 or not parts[2]:
            continue
        controllers, path = parts[1], parts[2]
        if controllers == "":
            return path
        if "name=systemd" in controllers.split(",") or fallback is None:
            fallback = path
    return fallback


def _gateway_pid() -> Optional[int]:
    try:
        from gateway.status import get_running_pid  # health: allow PLC0415 -- gateway.status imports the process registry; a top-level import closes the cycle

        pid = get_running_pid(cleanup_stale=False)
        return int(pid) if pid else None
    except (ImportError, OSError, TypeError, ValueError) as exc:
        logger.debug("Could not resolve the gateway PID for the cgroup check: %s", exc)
        return None


def _is_gateway_unit(name: str) -> bool:
    return name.endswith(".service") and "hermes-gateway" in name


def _unit_of(cgroup_path: str) -> Optional[str]:
    name = cgroup_path.rstrip("/").rsplit("/", 1)[-1]
    return name or None


def _compute_in_gateway_cgroup() -> bool:
    mine = _cgroup_path(os.getpid())
    if not mine:
        return False
    gateway_pid = _gateway_pid()
    if gateway_pid is not None:
        gateway_cgroup = _cgroup_path(gateway_pid)
        if gateway_cgroup:
            gateway_cgroup = gateway_cgroup.rstrip("/") or "/"
            return mine == gateway_cgroup or mine.startswith(gateway_cgroup + "/")
    # Gateway PID unreadable: infer from our own unit name.
    unit = _unit_of(mine)
    return bool(unit and _is_gateway_unit(unit))


def in_gateway_cgroup() -> bool:
    """Whether this process lives in the gateway's cgroup (or a descendant).

    Cached for the lifetime of the process; Linux only; never raises."""
    if not _IS_LINUX:
        return False
    global _in_gateway_cgroup
    if _in_gateway_cgroup is None:
        with _lock:
            if _in_gateway_cgroup is None:
                _in_gateway_cgroup = _compute_in_gateway_cgroup()
    return bool(_in_gateway_cgroup)


def gateway_unit_name() -> Optional[str]:
    """The gateway unit (e.g. ``hermes-gateway.service``) for ``BindsTo=``/``After=``."""
    gateway_pid = _gateway_pid()
    if gateway_pid is not None:
        gateway_cgroup = _cgroup_path(gateway_pid)
        unit = _unit_of(gateway_cgroup) if gateway_cgroup else None
        if unit:
            return unit
    mine = _cgroup_path(os.getpid())
    unit = _unit_of(mine) if mine else None
    return unit if unit and _is_gateway_unit(unit) else None


# --- config switch ----------------------------------------------------------

def _read_switch() -> bool:
    """``terminal.command_scope``: absent/auto/true -> on; off/false -> off;
    anything else -> on with one warning. Read raw so a default merge cannot
    invent the key (no ``config_defaults`` entry on purpose)."""
    global _switch_warned
    value = None
    try:
        from hermes_cli.config import read_raw_config  # health: allow PLC0415 -- keep runtime config reads off this module's import path

        raw = read_raw_config()
        section = raw.get("terminal") if isinstance(raw, dict) else None
        if isinstance(section, dict):
            value = section.get("command_scope")
    except Exception:
        logger.debug("Could not read terminal.command_scope; keeping command scopes on", exc_info=True)
        return True
    if value is None:
        return True
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"auto", "true", "on", "yes", "1"}:
        return True
    if text in {"off", "false", "no", "0"}:
        return False
    with _lock:
        if not _switch_warned:
            _switch_warned = True
            logger.warning(
                "terminal.command_scope=%r is not recognised; enabling per-command memory "
                "scopes. Use auto/true or off/false.", value)
    return True


def command_scope_enabled() -> bool:
    """Read the switch per command (``read_raw_config`` is signature-cached), so a
    config edit applies to the next command without restarting the gateway."""
    return _IS_LINUX and _read_switch()


# --- availability -----------------------------------------------------------

def _scope_available() -> bool:
    try:
        from gateway.systemd_scope import _systemd_run_user_scope_available  # health: allow PLC0415 -- optional host probe; keeps supervisor deps lazy

        return bool(_systemd_run_user_scope_available())
    except Exception:
        logger.debug("Could not probe systemd-run --user --scope", exc_info=True)
        return False


def _warn_unavailable_once(detail: str) -> None:
    global _unavailable_warned
    with _lock:
        if _unavailable_warned:
            return
        _unavailable_warned = True
    logger.warning(
        "Per-command memory scopes are unavailable (%s); terminal commands keep sharing "
        "the gateway cgroup, where one OOM can take the gateway and every bot down.", detail)


# --- argv -------------------------------------------------------------------

def _sanitize(text: str) -> str:
    return _UNIT_NAME_RE.sub("-", text)


def _new_unit_name(suffix: str) -> str:
    global _unit_counter
    with _lock:
        _unit_counter += 1
        counter = _unit_counter
    tail = f"-{counter}"
    stem = _sanitize(str(suffix) or "cmd") or "cmd"
    budget = _MAX_UNIT_LEN - len(_UNIT_SUFFIX) - len(UNIT_PREFIX) - len(tail)
    return f"{UNIT_PREFIX}{stem[:max(budget, 1)]}{tail}{_UNIT_SUFFIX}"


def build_command_scope_argv(argv: Sequence[str], unit: str, gateway_unit: Optional[str]) -> list[str]:
    """The exact contract argv: sibling scope in ``app.slice`` (no ``--slice``),
    no ``--collect`` (it would erase ``Result``/``MemoryPeak``)."""
    binary = shutil.which("systemd-run")
    if binary is None:
        return list(argv)
    scoped = [
        binary, "--user", "--scope", "--quiet", "--expand-environment=no",
        f"--unit={unit}",
        "--property=MemoryAccounting=yes",
        f"--property=MemoryMax={MEMORY_MAX_BYTES}",
        "--property=MemorySwapMax=0",
    ]
    if gateway_unit:
        scoped += [f"--property=BindsTo={gateway_unit}", f"--property=After={gateway_unit}"]
    scoped += ["--", *argv]
    return scoped


def prepare_command_scope(argv: Sequence[str], suffix: str) -> ScopedCommand:
    """Wrap *argv* in a capped transient scope when this process is in the
    gateway cgroup and the host/user manager can create one; otherwise return it
    unchanged (with a single warning when the scope is expected but unavailable)."""
    original = list(argv)
    if not _IS_LINUX or not command_scope_enabled() or not in_gateway_cgroup():
        return ScopedCommand(original, None)
    if not _scope_available():
        _warn_unavailable_once("systemd-run --user --scope is unavailable")
        return ScopedCommand(original, None)
    if shutil.which("systemd-run") is None:
        _warn_unavailable_once("systemd-run disappeared after the availability probe")
        return ScopedCommand(original, None)
    unit = _new_unit_name(suffix)
    return ScopedCommand(build_command_scope_argv(original, unit, gateway_unit_name()), unit)


def scope_env(env: dict[str, str]) -> dict[str, str]:
    """The spawn env a wrapped command needs to reach the user manager's bus."""
    try:
        from gateway.systemd_scope import systemd_user_bus_env  # health: allow PLC0415 -- optional bus helper; keeps supervisor deps lazy

        return systemd_user_bus_env(env)
    except Exception:
        logger.debug("Could not derive the user bus env for a command scope", exc_info=True)
        return env


# --- result inspection ------------------------------------------------------

def _systemctl() -> Optional[str]:
    return shutil.which("systemctl")


def _run_systemctl(args: Sequence[str], timeout: float = 3.0) -> Optional[subprocess.CompletedProcess]:
    binary = _systemctl()
    if binary is None:
        return None
    try:
        return subprocess.run(
            [binary, "--user", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            env=scope_env({}),
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("systemctl --user %s failed: %s", " ".join(args), exc)
        return None


def scope_result(unit: str) -> dict[str, str]:
    """Best-effort ``Result``/``MemoryPeak`` of a finished scope (never raises)."""
    result = _run_systemctl(["show", unit, "-p", "Result", "-p", "MemoryPeak"], timeout=2.0)
    if result is None or result.returncode != 0:
        return {}
    props: dict[str, str] = {}
    for line in (result.stdout or "").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            props[key.strip()] = value.strip()
    return props


def reset_failed(unit: str) -> None:
    """Release a failed transient scope (no ``--collect`` means the unit lingers)."""
    _run_systemctl(["reset-failed", unit], timeout=3.0)


def annotate_memory_kill(result: dict, unit: str) -> None:
    """Append the literal memory-cap notice when *unit* reports ``Result=oom-kill``.

    Only consulted for a non-zero/signal exit (a clean rc=0 command skips the
    systemctl round-trip). ``returncode``/signal semantics are left untouched."""
    try:
        returncode = result.get("returncode")
        if returncode is None or returncode == 0:
            return
        props = scope_result(unit)
        if props.get("Result") == "oom-kill":
            notice = MEMORY_KILL_NOTICE.format(unit=unit)
            output = result.get("output") or ""
            result["output"] = f"{output.rstrip()}\n{notice}" if output else notice
        if props and props.get("Result") not in (None, "success"):
            reset_failed(unit)
    except Exception:
        logger.debug("Could not annotate a command scope result for %s", unit, exc_info=True)


def annotate_session_memory_kill(session) -> None:
    """Append the literal memory-cap notice to a finished background session's buffer.

    Mirrors :func:`annotate_memory_kill` for the ``ProcessSession`` output tail: skips
    the systemctl round-trip on a clean exit, appends the notice once when the scope
    reports ``Result=oom-kill``, and releases a failed scope unit. Never raises."""
    unit = getattr(session, "systemd_unit", "")
    if not unit:
        return
    try:
        exit_code = getattr(session, "exit_code", None)
        if exit_code is None or exit_code == 0:
            return
        props = scope_result(unit)
        result = props.get("Result")
        if result == "oom-kill":
            notice = MEMORY_KILL_NOTICE.format(unit=unit)
            if notice not in (getattr(session, "output_buffer", "") or ""):
                buffer = session.output_buffer or ""
                sep = "" if not buffer else ("" if buffer.endswith("\n") else "\n")
                session.append_output(f"{sep}{notice}")
        if props and result not in (None, "success"):
            reset_failed(unit)
    except Exception:
        logger.debug("Could not annotate a background command scope result for %s", unit, exc_info=True)
