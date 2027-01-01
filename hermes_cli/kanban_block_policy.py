"""Kernel policy for typed, reasoned ``blocked`` kanban cards.

A blocked card must say *why* it is parked (a human routing decision) and what
kind of block it is, from creation onward — a status-only ``blocked`` card is
indistinguishable from a crash and starves the board. ``kanban_db`` imports
these names for its own checks, so surfaces keep reading them from the kernel.
"""

from __future__ import annotations

from typing import Optional

# Typed block reasons (routing in ``_route_block``); ``None`` = legacy un-typed.
VALID_BLOCK_KINDS = {"dependency", "needs_input", "capability", "transient"}

# Same-reason block -> unblock -> re-block cycles before routing to ``triage``.
# Counts unblock recurrences, NOT dispatcher failures (``DEFAULT_FAILURE_LIMIT``).
BLOCK_RECURRENCE_LIMIT = 2


def require_block_reason(reason: Optional[str]) -> None:
    """Reject an empty block reason; a block without one is not a decision."""
    if reason is None or not reason.strip():
        raise ValueError("block reason is required")


def validate_block_requirements(
    initial_status: str, block_kind: Optional[str], block_reason: Optional[str],
) -> None:
    """Enforce the create-time contract for a blocked card.

    ``block_kind``/``block_reason`` are only meaningful with
    ``initial_status="blocked"``; that status always resolves to a blocked task
    (``kanban_db_graph.initial_task_state``) and must carry both.
    """
    if initial_status != "blocked":
        if block_kind is not None or block_reason is not None:
            raise ValueError("block_kind/block_reason require initial_status='blocked'")
        return
    if block_kind not in VALID_BLOCK_KINDS:
        raise ValueError(
            f"initial_status='blocked' requires block_kind in {sorted(VALID_BLOCK_KINDS)}"
        )
    require_block_reason(block_reason)
