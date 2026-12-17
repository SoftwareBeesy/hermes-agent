"""The read pool's ceilings and queue metric follow their environment knobs.

``readpool`` decides how many read connections one ``state.db`` and the whole process may hold.
The constants used to be hard-coded module values, so a gateway serving dozens of profiles had
no operational way to size them without a code patch: past the process ceiling every read
degraded to the locked writer connection. These tests pin the env-driven ceilings (defaults
8 / 24 unchanged), the dimensioning/queue lines, and the counter that feeds them.

The module is reloaded per test because the knobs are read at import time; ``_holder`` imported
``_read_budget_for`` by name, and a reload keeps the same module dict its ``__globals__`` sees.
"""

import importlib
import logging

import pytest

from persistence.sqlite import _holder
from persistence.sqlite._holder import StoreHolder
from persistence.sqlite._state import readpool
from persistence.sqlite.conversation._store.sessions import create_session

ENV_MAX = "HERMES_STATE_READ_POOL_MAX"
ENV_PROCESS = "HERMES_STATE_READ_POOL_PROCESS_MAX"
ENV_STATS = "HERMES_STATE_READ_POOL_STATS_SECONDS"


class _Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now


@pytest.fixture(autouse=True)
def _fresh_readpool(monkeypatch):
    for name in (ENV_MAX, ENV_PROCESS, ENV_STATS):
        monkeypatch.delenv(name, raising=False)
    importlib.reload(readpool)
    yield
    for name in (ENV_MAX, ENV_PROCESS, ENV_STATS):
        monkeypatch.delenv(name, raising=False)
    importlib.reload(readpool)


def _live_holder(tmp_path, monkeypatch, name):
    db = StoreHolder(tmp_path / name / "state.db")
    create_session(db, "s", "test")
    monkeypatch.setattr(db, "_wal_active", True)
    return db


def test_defaults_are_unchanged():
    assert (readpool._READ_POOL_MAX, readpool._READ_POOL_PROCESS_MAX) == (8, 24)
    assert readpool._POOL_STATS_INTERVAL_S == 300


def test_invalid_env_keeps_the_default_with_one_warning(monkeypatch, caplog):
    monkeypatch.setenv(ENV_MAX, "not-a-number")
    monkeypatch.setenv(ENV_PROCESS, "0")
    with caplog.at_level(logging.WARNING, logger="hermes_state"):
        importlib.reload(readpool)
    assert (readpool._READ_POOL_MAX, readpool._READ_POOL_PROCESS_MAX) == (8, 24)
    warnings = [r for r in caplog.records if "ignoring" in r.getMessage()]
    assert len(warnings) == 2
    assert ENV_MAX in warnings[0].getMessage() and "not-a-number" in warnings[0].getMessage()
    assert ENV_PROCESS in warnings[1].getMessage()


def test_process_ceiling_follows_env(tmp_path, monkeypatch):
    """Five databases, one process ceiling of three: exactly three concurrent reads get a
    process permit and the other two degrade to their writer connection."""
    monkeypatch.setenv(ENV_MAX, "1")
    monkeypatch.setenv(ENV_PROCESS, "3")
    importlib.reload(readpool)
    assert (readpool._READ_POOL_MAX, readpool._READ_POOL_PROCESS_MAX) == (1, 3)

    degraded = []
    real_note = _holder.note_read_pool_exhausted

    def _note(path):
        degraded.append(str(path))
        real_note(path)

    monkeypatch.setattr(_holder, "note_read_pool_exhausted", _note)

    holders, opened = [], []
    try:
        for i in range(5):
            db = _live_holder(tmp_path, monkeypatch, f"db{i}")
            holders.append(db)
            opened.append(db._get_read_conn())
        assert readpool._read_permits_in_use == 3
    finally:
        for db, conn in zip(holders, opened):
            if conn is not None:
                db._read_pool.put(conn)
        for db in holders:
            db.close()

    assert sum(conn is not None for conn in opened) == 3
    assert len(degraded) == 2


def test_stats_line_periodic(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(ENV_STATS, "1")
    importlib.reload(readpool)
    clock = _Clock()
    monkeypatch.setattr(readpool.time, "monotonic", clock.monotonic)
    budget = readpool._read_budget_for(tmp_path / "state.db")

    with caplog.at_level(logging.INFO, logger="hermes_state"):
        budget.acquire(None)
        budget.release()
        clock.now = 0.5
        budget.acquire(None)
        budget.release()
        clock.now = 1.0
        budget.acquire(None)
        budget.release()

    lines = [r.getMessage() for r in caplog.records
             if r.levelno == logging.INFO and r.getMessage().startswith("read_pool_stats")]
    assert len(lines) == 2, lines
    for field in ("db_abertos=", "read_permits_em_uso=", "esperas_por_escritor=",
                  "read_pool_max=", "process_max="):
        assert field in lines[0]


def test_stats_zero_disables_the_line(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(ENV_STATS, "0")
    importlib.reload(readpool)
    assert readpool._POOL_STATS_INTERVAL_S == 0
    budget = readpool._read_budget_for(tmp_path / "state.db")

    with caplog.at_level(logging.INFO, logger="hermes_state"):
        budget.acquire(None)
        budget.release()

    assert not [r for r in caplog.records if "read_pool_stats" in r.getMessage()]


def test_limits_and_overcommit_name_the_knob(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv(ENV_MAX, "1")
    monkeypatch.setenv(ENV_PROCESS, "2")
    importlib.reload(readpool)

    with caplog.at_level(logging.INFO, logger="hermes_state"):
        budgets = [readpool._read_budget_for(tmp_path / f"db{i}.db") for i in range(3)]

    assert len(budgets) == 3
    limits = [r.getMessage() for r in caplog.records
              if r.getMessage().startswith("read_pool_limits")]
    assert len(limits) == 1
    assert "read_pool_max=1" in limits[0] and "read_pool_process_max=2" in limits[0]
    assert "bancos_cobertos=2" in limits[0]

    overcommit = [r for r in caplog.records if "read_pool_overcommit" in r.getMessage()]
    assert len(overcommit) == 1
    message = overcommit[0].getMessage()
    assert "db_abertos=3" in message and "bancos_cobertos=2" in message
    assert "bancos_degradados=1" in message
    assert "HERMES_STATE_READ_POOL_PROCESS_MAX" in message and "3" in message
