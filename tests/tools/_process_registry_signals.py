"""Shared signal/contention helpers for the process-registry tests."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import psutil


def _wait_until(predicate, timeout: float = 5.0, interval: float = 0.05) -> bool:
    """Poll a predicate until it returns truthy or the timeout elapses."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def _spy_termination_signals(monkeypatch) -> list:
    """Record every signal the termination path emits for the current PID.

    A refused termination is then proven by the absence of a signal rather than
    by watching the process stay alive for a wall-clock window.
    """
    from terminal_backends import process_registry_termination as termination_mod

    sent = []

    def _recorder(method):
        def _record(proc, *args, **kwargs):
            sent.append((method, proc.pid))
        return _record

    def _record_os_kill(pid, sig):
        # ``os.kill(pid, 0)`` is the liveness probe the identity guard itself
        # uses; only a non-zero signal is an actual termination request.
        if sig:
            sent.append(("os.kill", pid, sig))

    # Record on psutil's methods rather than replacing ``psutil.Process``: the
    # live-system guard walks the real Process tree during cleanup, and a fake
    # class would make its subtree check reject the test's own child.
    monkeypatch.setattr(psutil.Process, "terminate", _recorder("terminate"))
    monkeypatch.setattr(psutil.Process, "kill", _recorder("kill"))
    # Swap the module's ``os`` reference, not ``os.kill`` itself: patching the
    # global would also swallow the finally-block ``Popen.kill()`` cleanup.
    monkeypatch.setattr(termination_mod, "os", SimpleNamespace(kill=_record_os_kill))
    return sent


class _ProbeLockSpy:
    """A probe lock that records when a caller has to wait for it.

    Proves the racing caller reached the gate and blocked behind the first
    probe, without timing how long it stayed there.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self.contended = threading.Event()

    def __enter__(self):
        if not self._lock.acquire(blocking=False):
            self.contended.set()
            self._lock.acquire()
        return self

    def __exit__(self, *exc_info):
        self._lock.release()
        return False