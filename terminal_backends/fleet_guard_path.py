"""PATH ordering for the fleet ``gh`` guard.

The wrapper in ``~/.hermes/frota/bin`` classifies its own argv and refuses a
merge without app identity. ``pm.user_facing`` promotes the PM stores to the
front of a bot session's PATH, which leaves ``~/.local/bin`` ahead of that
wrapper, so the bot's ``gh`` resolved the real binary and the personal keyring
instead. This module is the reusable piece: it moves the guard dir to the
front of any PATH and measures the PATH the terminal backend actually builds.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from hermes_constants import get_hermes_home
from hermes_platform.resolver import known_dirs


def guard_dirs() -> tuple[str, ...]:
    return tuple(str(d) for d in known_dirs.fleet_guard_dirs())


def _norm(entry: str) -> str:
    return os.path.normcase(os.path.normpath(entry))


def _is_user_local_bin(entry: str) -> bool:
    parts = Path(entry).parts
    return len(parts) >= 2 and parts[-2:] == (".local", "bin")


def guard_first(path: str) -> str:
    """Reorder *path*: drop every guard-dir occurrence, then prepend each guard dir once.

    Idempotent, never duplicates an entry, keeps the relative order of everything
    else, and never removes ``/usr/bin`` or ``/usr/local/bin``.
    """
    dirs = guard_dirs()
    if not dirs:
        return path or ""
    entries = [e for e in (path or "").split(os.pathsep) if e]
    guard_keys = {_norm(d) for d in dirs}
    rest = [e for e in entries if _norm(e) not in guard_keys]
    return os.pathsep.join([*dirs, *rest])


def _profile_name() -> str:
    return os.environ.get("HERMES_PROFILE") or Path(get_hermes_home()).name


def audit() -> tuple[bool, str]:
    """Measure the terminal backend's real PATH and report whether the guard leads."""
    # Local import on purpose: local.py imports this module, so a top-level import
    # here would close the cycle.
    from terminal_backends.local import _make_run_env  # health: allow PLC0415 -- local.py imports this module; a top-level import closes the cycle

    profile = _profile_name()
    dirs = guard_dirs()
    if not dirs:
        return True, f"ok: sem wrapper da frota neste host ({profile})"
    path = _make_run_env({}).get("PATH", "")
    entries = [e for e in path.split(os.pathsep) if e]
    guard_keys = {_norm(d) for d in dirs}
    guard_index = next((i for i, e in enumerate(entries) if _norm(e) in guard_keys), None)
    local_index = next((i for i, e in enumerate(entries) if _is_user_local_bin(e)), None)
    usr_bin_present = any(_norm(e) == _norm("/usr/bin") for e in entries)
    if guard_index is not None and (local_index is None or guard_index < local_index) and usr_bin_present:
        return True, f"ok: frota/bin/gh em primeiro ({profile})"
    return False, f"FALHA: frota/bin/gh fora do primeiro lugar ({profile}): {os.pathsep.join(entries[:3])}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the guard dir leads the bot PATH")
    args = parser.parse_args(argv)
    if not args.check:
        parser.print_help()
        return 0
    ok, message = audit()
    print(message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())