"""Why a kanban run died: the cause a run's free-text ``error`` used to hide.

``task_runs.death_cause`` is written once, by :func:`hermes_cli.kanban_db._end_run`,
so every close path names its cause the same way. This module only derives the
label; it never changes ``outcome``/``status`` or the retry decision.
"""

from __future__ import annotations

import json
import subprocess
from typing import Optional

DEATH_CAUSE_HOST_REBOOT = "host_reboot"
DEATH_CAUSE_ENGINE_RESTART = "engine_restart"
DEATH_CAUSE_WORKER_LOST = "worker_lost"
DEATH_CAUSE_NO_VERDICT = "no_verdict"
DEATH_CAUSE_ITERATION_CEILING = "iteration_ceiling"
DEATH_CAUSE_ADMISSION_FAILURE = "admission_failure"
DEATH_CAUSE_OTHER = "other"

DEATH_CAUSES = (
    DEATH_CAUSE_HOST_REBOOT,
    DEATH_CAUSE_ENGINE_RESTART,
    DEATH_CAUSE_WORKER_LOST,
    DEATH_CAUSE_NO_VERDICT,
    DEATH_CAUSE_ITERATION_CEILING,
    DEATH_CAUSE_ADMISSION_FAILURE,
    DEATH_CAUSE_OTHER,
)

NON_DEATH_OUTCOMES = frozenset({
    "completed", "blocked", "review_requested", "changes_requested",
    "scheduled", "ok", "skipped_locked", "idle",
})

# A worker cannot survive the boot; a death in the first minutes after it is
# the reboot's consequence, not a new fault.
_HOST_REBOOT_WINDOW_SECONDS = 600
_ENGINE_EXIT_CODES = frozenset({130, 143})
_JOURNALCTL_TIMEOUT_SECONDS = 5


def is_death_outcome(outcome: Optional[str]) -> bool:
    """True when ``outcome`` names a run that ended without finishing its work."""
    return bool(outcome) and outcome not in NON_DEATH_OUTCOMES


def _as_int(value) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _contains(text: str, *needles: str) -> bool:
    lowered = (text or "").lower()
    return any(needle in lowered for needle in needles)


def derive_death_cause(
    *,
    outcome: Optional[str],
    error: Optional[str] = None,
    exit_code=None,
    exit_kind: Optional[str] = None,
    interrupt_cause: Optional[str] = None,
    started_at=None,
    died_at=None,
    last_alive_at=None,
    boot_time=None,
) -> Optional[str]:
    """First matching cause wins; ``None`` only for a non-death ``outcome``.

    Precedence: host reboot, engine restart, no verdict, iteration ceiling,
    admission failure, worker lost, other. ``exit_kind`` is accepted for
    callers that have it; the current rules read the exit code and the error.

    exit code 0 outranks the inferred causes: the direct exit fact is stronger
    evidence than free text that may also appear in the transcript of a run
    that exited cleanly. The ladder is pinned by
    ``test_precedencia_da_escada_com_sinais_sobrepostos``, so reordering it is
    a deliberate, visible change.

    The reboot window is anchored on the worker's last sign of life, never on
    the reclaim instant: the reclaim can arrive hours after the boot. The price
    of that anchor is a false negative — a worker that sat longer than
    ``_HOST_REBOOT_WINDOW_SECONDS`` without a heartbeat *before* the machine
    went down is labelled ``worker_lost``, even though the reboot is what ended
    it. The label is a floor on reboots, not a count of them, and that is
    accepted: the reclaim anchor would mislabel every late reclaim as a reboot.
    """
    if not is_death_outcome(outcome):
        return None
    error_text = error or ""
    code = _as_int(exit_code)
    started = _as_int(started_at)
    died = _as_int(died_at)
    boot = _as_int(boot_time)

    if boot is not None and started is not None and died is not None and started < boot:
        alive = _as_int(last_alive_at)
        if alive is not None and alive <= boot:
            # The window is measured from the worker's last sign of life: the reclaim
            # can arrive long after the boot, so the reclaim instant says nothing about
            # when the worker died. A heartbeat *after* the boot is not evidence of life
            # before it (a claim extension touches it), so it is ignored and the reclaim
            # stays the only anchor left.
            if 0 <= boot - alive <= _HOST_REBOOT_WINDOW_SECONDS:
                return DEATH_CAUSE_HOST_REBOOT
        elif 0 <= died - boot <= _HOST_REBOOT_WINDOW_SECONDS:
            return DEATH_CAUSE_HOST_REBOOT

    if (
        interrupt_cause == "engine_shutdown"
        or code in _ENGINE_EXIT_CODES
        or _contains(error_text, "owner admission settled interrupted")
    ):
        return DEATH_CAUSE_ENGINE_RESTART

    if (
        _contains(error_text, "protocol violation", "without kanban_complete")
        or code == 0
    ):
        return DEATH_CAUSE_NO_VERDICT

    if (
        _contains(error_text, "iteration budget exhausted")
        or (outcome == "timed_out" and _contains(error_text, "500/500"))
    ):
        return DEATH_CAUSE_ITERATION_CEILING

    if _contains(
        error_text,
        "owner admission settled failed",
        "spawn_failures",
        "spawn failed",
    ):
        return DEATH_CAUSE_ADMISSION_FAILURE

    if _contains(
        error_text,
        "managed worker lost",
        "managed_worker_failed",
        "not alive",
        "eoferror",
    ):
        return DEATH_CAUSE_WORKER_LOST

    return DEATH_CAUSE_OTHER


def current_boot_time() -> Optional[int]:
    """Host boot time in epoch seconds: ``/proc/stat`` btime, else journalctl."""
    return _boot_time_from_proc() or _boot_time_from_journalctl()


def _boot_time_from_proc() -> Optional[int]:
    try:
        with open("/proc/stat", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("btime "):
                    return _as_int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def _boot_time_from_journalctl() -> Optional[int]:
    """Fallback for hosts without ``/proc``; the newest boot's first entry is its boot."""
    try:
        completed = subprocess.run(
            ["journalctl", "--list-boots", "-o", "json"],
            check=False, capture_output=True, text=True, timeout=_JOURNALCTL_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0 or not completed.stdout.strip():
        return None
    try:
        boots = json.loads(completed.stdout)
    except ValueError:
        return None
    if not isinstance(boots, list) or not boots:
        return None
    newest = boots[-1] if isinstance(boots[-1], dict) else {}
    for key in ("boot_time", "first_entry", "kernel_time"):
        value = _as_int(newest.get(key))
        if value is not None:
            # journalctl's *_entry float fields are microseconds.
            return value // 1_000_000 if value > 10_000_000_000 else value
    return None
