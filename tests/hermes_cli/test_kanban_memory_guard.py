"""Memory-aware kanban dispatch guard (OOF-30 / OOF-77).

Two production incidents shared the same failure shape: no
``kanban.max_in_progress`` configured, a busy board, and a small hosted VM —
the dispatcher fanned out 26-31 concurrent workers, the host swap-thrashed,
and the whole machine (dashboard included) became unreachable.

Covers the two safeguards added in response:

1. :func:`hermes_cli.kanban_db_memory_guard.derive_default_max_in_progress` /
   :func:`hermes_cli.kanban_db_dispatch.resolve_max_in_progress` — memory-derived
   default global concurrency cap when the operator never set one.
2. The live memory-pressure guard inside ``dispatch_once`` — critical
   pressure spawns nothing; elevated pressure spawns at most one; unknown
   imposes no restriction (fail-open).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_dispatch as kbd
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_memory_guard as kbmg


def _patch_memory_seams(monkeypatch, sample_fn):
    """O seam de memória vive nos dois módulos: os call sites do dispatch leem
    o re-export e o fallback de ``_memory_pressure_level`` lê o módulo guard."""
    monkeypatch.setattr(kbd, "_system_memory_sample", sample_fn)
    monkeypatch.setattr(kbmg, "_system_memory_sample", sample_fn)


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    """Isolated HERMES_HOME with an empty kanban DB."""
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


GIB = 1024 * 1024  # KiB per GiB


# ---------------------------------------------------------------------------
# derive_default_max_in_progress / resolve_max_in_progress
# ---------------------------------------------------------------------------


def test_derived_cap_small_vm_floors_at_two():
    # 1 GiB VM (the incident shape): 1024 // 512 = 2 workers.
    assert kbd.derive_default_max_in_progress({"mem_total_kib": 1 * GIB}) == 2
    # Even tiny VMs keep a floor of 2 so boards still make progress.
    assert kbd.derive_default_max_in_progress({"mem_total_kib": GIB // 4}) == 2




def test_derived_cap_fails_open_without_memtotal():
    assert kbd.derive_default_max_in_progress({}) is None
    assert kbd.derive_default_max_in_progress({"mem_total_kib": 0}) is None
    assert kbd.derive_default_max_in_progress({"mem_total_kib": -5}) is None
    assert kbd.derive_default_max_in_progress({"mem_total_kib": True}) is None
    assert kbd.derive_default_max_in_progress({"mem_total_kib": "1048576"}) is None


def test_resolve_max_in_progress_explicit_config_wins(monkeypatch):
    monkeypatch.setattr(
        kbd, "_system_memory_sample", lambda: {"mem_total_kib": 1 * GIB}
    )
    # Operator said 6 on a 1 GiB box — their call, even above the derived 2.
    assert kbd.resolve_max_in_progress(6) == 6
    assert kbd.resolve_max_in_progress(1) == 1


def test_resolve_max_in_progress_derives_when_unset(monkeypatch):
    monkeypatch.setattr(
        kbd, "_system_memory_sample", lambda: {"mem_total_kib": 1 * GIB}
    )
    assert kbd.resolve_max_in_progress(None) == 2


def test_resolve_max_in_progress_unset_and_unknown_memory_is_uncapped(monkeypatch):
    _patch_memory_seams(monkeypatch, dict)
    assert kbd.resolve_max_in_progress(None) is None


# ---------------------------------------------------------------------------
# _memory_pressure_level
# ---------------------------------------------------------------------------






# ---------------------------------------------------------------------------
# dispatch_once under pressure
# ---------------------------------------------------------------------------


def _pressure_sample(level: str) -> dict:
    # 64 GiB total: the derived default cap (64/512 MiB -> clamped 8) must not
    # interfere with what each test isolates, and the ok/elevated levels must
    # leave enough FREE memory for the admission gate's 4 GiB floor to pass.
    total = 64 * GIB
    if level == "critical":
        return {"mem_available_kib": 32 * 1024, "mem_total_kib": total}
    if level == "elevated":
        return {"mem_available_kib": 8 * GIB, "mem_total_kib": total}
    return {"mem_available_kib": 32 * GIB, "mem_total_kib": total}


def test_dispatch_spawns_nothing_under_critical_pressure(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    _patch_memory_seams(monkeypatch, lambda: _pressure_sample("critical"))
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        for title in ("a", "b", "c"):
            kb.create_task(conn, title=title, assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert not spawns
    assert not res.spawned
    assert res.memory_pressure == "critical"


def test_dispatch_critical_pressure_defers_not_drops(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """Tasks skipped under pressure stay 'ready' and spawn once memory clears."""
    sample = {"value": _pressure_sample("critical")}
    _patch_memory_seams(monkeypatch, lambda: sample["value"])
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        task = kb.create_task(conn, title="a", assignee="alice")
        kbd.dispatch_once(conn, spawn_fn=fake_spawn)
        assert not spawns
        row = kb.get_task(conn, task)
        assert row is not None and row.status == "ready"

        sample["value"] = _pressure_sample("ok")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert spawns == [task]
    assert res.memory_pressure is None


def test_dispatch_elevated_pressure_spawns_at_most_one(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    _patch_memory_seams(monkeypatch, lambda: _pressure_sample("elevated"))
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        for title in ("a", "b", "c"):
            kb.create_task(conn, title=title, assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert len(spawns) == 1
    assert res.memory_pressure == "elevated"


def test_dispatch_elevated_pressure_does_not_widen_tighter_budget(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """A caller cap already at 0 remaining must not be widened to 1."""
    _patch_memory_seams(monkeypatch, lambda: _pressure_sample("elevated"))
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        running = kb.create_task(conn, title="running", assignee="alice")
        kb.claim_task(conn, running)
        kb.create_task(conn, title="ready", assignee="bob")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn, max_in_progress=1)

    assert not spawns
    assert not res.spawned


def test_dispatch_unknown_pressure_imposes_no_restriction(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    _patch_memory_seams(monkeypatch, dict)
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        for title in ("a", "b", "c"):
            kb.create_task(conn, title=title, assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert len(spawns) == 3
    assert res.memory_pressure is None


def test_dispatch_critical_pressure_still_runs_reclaim_bookkeeping(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """The guard must only stop NEW spawns — reclaim/promotion still run."""
    _patch_memory_seams(monkeypatch, lambda: _pressure_sample("critical"))
    with kbc.connect() as conn:
        parent = kb.create_task(conn, title="parent", assignee="alice")
        child = kb.create_task(
            conn, title="child", assignee="alice", parents=[parent],
        )
        conn.execute("UPDATE tasks SET status = 'done' WHERE id = ?", (parent,))
        res = kbd.dispatch_once(conn, spawn_fn=lambda *a, **k: 42)
        row = kb.get_task(conn, child)

    # Promotion (todo -> ready once parents are done) happened despite the
    # spawn freeze.
    assert res.memory_pressure == "critical"
    assert row is not None
    assert row.status == "ready"


# ---------------------------------------------------------------------------
# Gate de admissão por RAM livre (kanban.min_free_mib)
# ---------------------------------------------------------------------------


def _free_sample(
    available_gib: float, total_gib: float = 8.0, swap_free_kib=None, swap_total_kib=None,
) -> dict:
    # Totais baixos de propósito: a fração livre tem que ficar acima dos 15%
    # do guard de pressão para o teste isolar o gate de admissão.
    sample = {
        "mem_available_kib": int(available_gib * GIB),
        "mem_total_kib": int(total_gib * GIB),
    }
    if swap_total_kib is not None:
        sample["swap_total_kib"] = swap_total_kib
    if swap_free_kib is not None:
        sample["swap_free_kib"] = swap_free_kib
    return sample


def test_admission_blocks_when_free_ram_below_floor(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """RAM livre abaixo do piso (4 GiB default) recusa o spawn; a tarefa fica ready."""
    monkeypatch.setattr(kbd, "_system_memory_sample", lambda: _free_sample(3))
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        for title in ("a", "b"):
            kb.create_task(conn, title=title, assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert not spawns
    assert not res.spawned
    assert res.admission_blocked == "floor"
    # O gate de admissão bloqueou — não o guard de pressão relativa.
    assert res.memory_pressure is None
    # Deferred, not dropped: as tarefas continuam prontas para o próximo tick.
    with kbc.connect() as conn:
        for row in kb.list_tasks(conn):
            assert row.status == "ready"


def test_admission_allows_spawn_when_free_ram_above_floor(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    monkeypatch.setattr(kbd, "_system_memory_sample", lambda: _free_sample(5))
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        for title in ("a", "b"):
            kb.create_task(conn, title=title, assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    # 5 GiB - 4 GiB = 1 GiB de folga -> 1024 // 300 = 3 vagas (teto 4).
    assert len(spawns) == 2
    assert res.admission_blocked is None


def test_admission_respects_configured_min_free_mib(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """O valor configurado chega ao gate pelo mesmo fio do run_daemon; inválido levanta ValueError."""
    monkeypatch.setattr(kbd, "_system_memory_sample", lambda: _free_sample(5))
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    def write_min_free(value):
        (kanban_home / "config.yaml").write_text(f"kanban:\n  min_free_mib: {value}\n")

    # 6144 > 5 GiB livres: recusa.
    write_min_free(6144)
    with kbc.connect() as conn:
        kb.create_task(conn, title="a", assignee="alice")
        res = kbd.dispatch_once(
            conn, spawn_fn=fake_spawn, min_free_mib=kbd.configured_min_free_mib(),
        )
    assert not spawns
    assert res.admission_blocked == "floor"

    # 2048 deixa 3 GiB de folga: admite.
    write_min_free(2048)
    with kbc.connect() as conn:
        res = kbd.dispatch_once(
            conn, spawn_fn=fake_spawn, min_free_mib=kbd.configured_min_free_mib(),
        )
    assert len(spawns) == 1
    assert res.admission_blocked is None

    # Config inválida não passa pelo parser — o chamador decide o fallback.
    for bad in ("abc", -1, True):
        with pytest.raises(ValueError):
            kbd.parse_min_free_mib(bad)
    assert kbd.parse_min_free_mib(None) is None
    assert kbd.parse_min_free_mib(0) == 0
    # Float coage como int(raw) — mesmo contrato de configured_max_in_progress.
    assert kbd.parse_min_free_mib(1.5) == 1


def test_admission_swap_free_below_1gib_blocks_spawn(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """RAM folgada mas swap quase esgotado também recusa (host já está no limite)."""
    monkeypatch.setattr(
        kbd, "_system_memory_sample",
        lambda: _free_sample(32, 64, swap_free_kib=512 * 1024, swap_total_kib=4 * GIB),
    )
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        for title in ("a", "b"):
            kb.create_task(conn, title=title, assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert not spawns
    assert res.admission_blocked == "swap"

    # Fronteira: exatamente 1 GiB livre de swap admite.
    monkeypatch.setattr(
        kbd, "_system_memory_sample",
        lambda: _free_sample(32, 64, swap_free_kib=1024 * 1024, swap_total_kib=4 * GIB),
    )
    with kbc.connect() as conn:
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)
    assert len(spawns) == 2
    assert res.admission_blocked is None


def test_admission_ignores_swap_when_none_is_configured(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """Máquina SEM swap (SwapTotal=0/ausente) não tem swap para esgotar: o
    swap_free=0 do /proc não pode recusar spawn — o piso de RAM já protege."""
    monkeypatch.setattr(
        kbd, "_system_memory_sample", lambda: _free_sample(5, swap_free_kib=0),
    )
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        for title in ("a", "b"):
            kb.create_task(conn, title=title, assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert len(spawns) == 2
    assert res.admission_blocked is None


def test_admission_psi_above_5_blocks_spawn(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """PSI memory some avg60 acima de 5 recusa, mesmo com RAM e swap folgados."""
    monkeypatch.setattr(kbd, "_system_memory_sample", lambda: _free_sample(32, 64))
    psi = {"value": {"memory": {"some_avg60": 7.5}}}
    monkeypatch.setattr(kbd, "_system_pressure_sample", lambda: psi["value"])
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        for title in ("a", "b"):
            kb.create_task(conn, title=title, assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert not spawns
    assert res.admission_blocked == "psi"

    # Fronteira: exatamente 5.0 admite; valor não numérico é ignorado.
    psi["value"] = {"memory": {"some_avg60": 5.0}}
    with kbc.connect() as conn:
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)
    assert len(spawns) == 2
    assert res.admission_blocked is None

    psi["value"] = {"memory": {"some_avg60": "alto"}}
    with kbc.connect() as conn:
        kb.create_task(conn, title="c", assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)
    assert len(spawns) == 3
    assert res.admission_blocked is None


def test_admission_resamples_memory_per_spawn(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """O gate re-lê a memória antes de CADA spawn: o 2º worker não entra se o 1º comeu a folga."""
    # 3 leituras do seam do dispatch: orçamento do tick, pré-spawn 1,
    # pré-spawn 2. O guard de pressão lê o seam do módulo guard por dentro
    # (contrato antigo), neutralizado pelo conftest.
    reads = [_free_sample(48, 64), _free_sample(48, 64), _free_sample(3)]
    monkeypatch.setattr(kbd, "_system_memory_sample", lambda: reads.pop(0))
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    with kbc.connect() as conn:
        first = kb.create_task(conn, title="a", assignee="alice")
        second = kb.create_task(conn, title="b", assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn)

    assert reads == []
    assert spawns == [first]
    assert second not in spawns
    assert res.admission_blocked == "floor"
    with kbc.connect() as conn:
        row = kb.get_task(conn, second)
        assert row is not None and row.status == "ready"


def test_admission_zero_opts_out_of_floor_only(
    kanban_home, all_assignees_spawnable, monkeypatch,
):
    """min_free_mib=0 desliga o piso de RAM, mas swap e PSI continuam recusando."""
    spawns = []

    def fake_spawn(task, workspace, board=None):
        spawns.append(task.id)
        return 42

    # 3 GiB livres com piso 0: admite (o default 4096 teria recusado).
    monkeypatch.setattr(kbd, "_system_memory_sample", lambda: _free_sample(3))
    with kbc.connect() as conn:
        for title in ("a", "b"):
            kb.create_task(conn, title=title, assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn, min_free_mib=0)
    assert len(spawns) == 2
    assert res.admission_blocked is None

    # Com piso 0, swap quase cheio AINDA recusa.
    spawns.clear()
    monkeypatch.setattr(
        kbd, "_system_memory_sample",
        lambda: _free_sample(3, swap_free_kib=256 * 1024, swap_total_kib=4 * GIB),
    )
    with kbc.connect() as conn:
        kb.create_task(conn, title="c", assignee="alice")
        res = kbd.dispatch_once(conn, spawn_fn=fake_spawn, min_free_mib=0)
    assert not spawns
    assert res.admission_blocked == "swap"


def test_daemon_resolves_min_free_mib_every_tick(kanban_home, monkeypatch):
    """O daemon relê kanban.min_free_mib a cada tick — editar config.yaml basta."""
    import threading

    seen = []
    values = iter([6144, 2048])
    monkeypatch.setattr(kbd, "configured_min_free_mib", lambda: next(values, None))
    real_dispatch = kbd.dispatch_once

    def spy(conn, **kwargs):
        seen.append(kwargs.get("min_free_mib"))
        return real_dispatch(conn, **kwargs)

    monkeypatch.setattr(kbd, "dispatch_once", spy)
    stop = threading.Event()
    kbd.run_daemon(
        interval=0.05, stop_event=stop,
        on_tick=lambda _res: stop.set() if len(seen) >= 2 else None,
    )
    assert seen == [6144, 2048]
