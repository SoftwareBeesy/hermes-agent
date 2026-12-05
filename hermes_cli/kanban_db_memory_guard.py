"""Núcleo do guard de memória do dispatcher kanban: cap derivado de MemTotal
(OOF-30/77) e gate de admissão por RAM livre (RAMADMIT).

Funções puras de decisão: quem tem a amostra passa a amostra — os seams de
leitura (``_system_memory_sample``/``_memory_pressure_level``) e a leitura de
config ficam em :mod:`hermes_cli.kanban_db_dispatch`, que re-exporta tudo daqui.
Assim ``kanban_db_dispatch`` (arquivo no teto do ratchet de tamanho) só guarda
a fiação do tick, e os números do gate vivem ao lado da decisão que os usa.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

# Assumed per-worker footprint for the derived cap; deliberately conservative
# so the cap errs toward fewer workers on small VMs.
MEMORY_GUARD_MB_PER_WORKER = 512

# Derived default bounds: never below 2 (smallest VM must still progress),
# never above 8 (more fan-out must be explicit in config).
DERIVED_MAX_IN_PROGRESS_FLOOR = 2
DERIVED_MAX_IN_PROGRESS_CEILING = 8

# Gate de admissão por RAM livre (RAMADMIT). Os números vêm da decisão do
# Carlos de 26/11 — "a regra é invariante de RAM: nunca deixar a máquina com
# menos de 4 GiB livres antes de admitir run" — depois de o kernel OOM killer
# ter morto o gateway e 20 workers de uma vez (04/12 05:49:36). O cap estático
# derivado de MemTotal e o guard de pressão relativo não veem o espaço absoluto
# livre: em um host de 64 GiB, 5 GiB livres é "ok" (7,8%) e o lote cheio é o
# que estoura a máquina.
ADMISSION_MIN_FREE_MIB_DEFAULT = 4096      # piso: nunca admitir com menos que isto livre
ADMISSION_WORKER_FOOTPRINT_MIB = 300       # semente; refinar com RSS observado
ADMISSION_MAX_BATCH = 4                    # teto de workers novos por lote/tick
ADMISSION_MIN_SWAP_FREE_MIB = 1024         # swap livre abaixo disto = recusa
ADMISSION_MAX_PSI_SOME_AVG60 = 5.0         # PSI memory some avg60 acima disto = recusa


def _system_memory_sample() -> dict:
    """Best-effort system memory snapshot (KiB values), ``{}`` when unknown.

    Local import keeps ``kanban_db`` importable without the gateway package.
    Module-level indirection is also the test seam — conftest patches this to
    ``{}`` so results don't depend on the CI runner's live memory.
    """
    try:
        from gateway.lifecycle_ledger import sample_memory
        return sample_memory() or {}
    except Exception:  # health: allow BLE001 -- leitura best-effort de /proc: falhar aberta ({}), nunca derrubar o tick
        return {}


def _memory_pressure_level(sample: Optional[Mapping[str, Any]] = None) -> str:
    """Classify system memory pressure: ok/elevated/critical/unknown.

    Reuses :func:`gateway.memory_status.classify_pressure` so "critical" matches
    the dashboard banner and lifecycle-ledger OOM heuristics. ``unknown``
    (non-Linux, read failure) imposes no restriction — never brick dispatch
    where /proc is unavailable.
    """
    if sample is None:
        sample = _system_memory_sample()
    if not sample:
        return "unknown"
    try:
        from gateway.memory_status import classify_pressure
        return classify_pressure(sample.get("mem_available_kib"), sample.get("mem_total_kib"))
    except Exception:  # health: allow BLE001 -- classify_pressure é best-effort: falha vira "unknown" (fail open)
        return "unknown"


def _system_pressure_sample() -> dict:
    """Best-effort PSI snapshot (``{"memory": {...}, "io": {...}}``), ``{}`` quando indisponível."""
    try:
        from gateway.lifecycle_ledger import sample_pressure_stall
        return sample_pressure_stall() or {}
    except Exception:  # health: allow BLE001 -- leitura best-effort de /proc: falhar aberta ({}), nunca derrubar o tick
        return {}


def derive_default_max_in_progress(sample: Mapping[str, Any]) -> Optional[int]:
    """Memory-derived default for ``kanban.max_in_progress`` when unset:
    ``clamp(MemTotal / MEMORY_GUARD_MB_PER_WORKER, FLOOR, CEILING)``. Returns
    ``None`` (no cap) when total memory is unknown, so macOS/Windows dev
    machines are unaffected. ``sample`` é obrigatória: o chamador lê o seam.
    """
    total_kib = sample.get("mem_total_kib")
    if isinstance(total_kib, bool) or not isinstance(total_kib, int) or total_kib <= 0:
        return None
    workers = (total_kib // 1024) // MEMORY_GUARD_MB_PER_WORKER
    return max(DERIVED_MAX_IN_PROGRESS_FLOOR, min(workers, DERIVED_MAX_IN_PROGRESS_CEILING))


def parse_min_free_mib(raw: Any) -> Optional[int]:
    """``kanban.min_free_mib`` -> int >= 0; None quando ausente; ValueError quando inválido.
    0 é opt-out explícito do piso (não do swap/PSI)."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError(f"kanban.min_free_mib={raw!r} is not an integer >= 0")
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"kanban.min_free_mib={raw!r} is not an integer >= 0") from exc
    if value < 0:
        raise ValueError(f"kanban.min_free_mib={raw!r} is not an integer >= 0")
    return value


def configured_min_free_mib() -> Optional[int]:
    """Lê ``kanban.min_free_mib`` da config; None quando ausente/inválido (o gate
    então usa o piso padrão). Espelho de :func:`configured_max_in_progress` —
    todo ponto de entrada de dispatch concorda no que está configurado."""
    try:
        from hermes_cli.config import load_config_readonly
        raw = (load_config_readonly() or {}).get("kanban", {}).get("min_free_mib")
        return parse_min_free_mib(raw)
    except Exception:  # health: allow BLE001 -- config ilegível não pode derrubar o tick: falha aberta para o piso padrão
        return None


def configured_max_in_progress() -> Optional[int]:
    """Read ``kanban.max_in_progress`` from config, or None when unset/invalid.

    Shared so every dispatch entry point agrees on "explicitly configured": a
    positive integer wins, anything else falls through to the derived default.
    """
    try:
        from hermes_cli.config import load_config_readonly
        raw = (load_config_readonly() or {}).get("kanban", {}).get("max_in_progress")
    except Exception:  # health: allow BLE001 -- config ilegível não pode derrubar o tick: cai para o cap derivado
        return None
    if raw is None:
        return None
    try:
        ival = int(raw)
    except (TypeError, ValueError):
        return None
    return ival if ival >= 1 else None


def admission_slots(
    *,
    sample: Mapping[str, Any],
    psi: Mapping[str, Any],
    min_free_mib: Optional[int] = None,
) -> tuple[Optional[int], str]:
    """``(vagas, motivo)`` para este lote. ``vagas is None`` = sem restrição (memória desconhecida).

    Função pura: recebe as amostras já lidas (o chamador as obtém dos seams de
    :mod:`hermes_cli.kanban_db_dispatch`). Ordem de decisão: swap livre → PSI →
    piso de RAM livre → vagas por pegada de worker."""
    min_free = ADMISSION_MIN_FREE_MIB_DEFAULT if min_free_mib is None else int(min_free_mib)
    min_free = max(0, min_free)
    if not sample:
        # Memória desconhecida não restringe — mesmo contrato do pressure
        # "unknown" (macOS/Windows nunca ficam sem spawn por falta de /proc).
        return None, ""
    mem_available_kib = sample.get("mem_available_kib")
    if isinstance(mem_available_kib, bool) or not isinstance(mem_available_kib, int):
        return None, ""
    swap_total_kib = sample.get("swap_total_kib")
    swap_free_kib = sample.get("swap_free_kib")
    if (
        isinstance(swap_total_kib, int)
        and not isinstance(swap_total_kib, bool)
        and swap_total_kib > 0
        and isinstance(swap_free_kib, int)
        and not isinstance(swap_free_kib, bool)
        and swap_free_kib < ADMISSION_MIN_SWAP_FREE_MIB * 1024
    ):
        # A regra de swap só vale quando há swap configurado: máquina sem swap
        # (SwapTotal=0) não tem swap para esgotar — o piso de RAM já a protege.
        return 0, "swap"
    psi_memory = (psi or {}).get("memory") or {}
    some_avg60 = psi_memory.get("some_avg60")
    if (
        isinstance(some_avg60, (int, float))
        and not isinstance(some_avg60, bool)
        and some_avg60 > ADMISSION_MAX_PSI_SOME_AVG60
    ):
        return 0, "psi"
    headroom_mib = mem_available_kib // 1024 - min_free
    slots = min(headroom_mib // ADMISSION_WORKER_FOOTPRINT_MIB, ADMISSION_MAX_BATCH)
    if slots <= 0:
        # Toda recusa carrega motivo: na faixa estreita (1..299 MiB de folga,
        # headroom insuficiente para um worker inteiro) quem manda é o piso.
        return 0, "floor"
    return slots, ""
