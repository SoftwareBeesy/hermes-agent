"""Refuse Kanban assignees no lane on this host can ever spawn (DSPGATE1).

The dispatcher records an assignee that has no local profile and no
``profiles_run_elsewhere`` marker in ``skipped_nonspawnable`` and leaves the
card in ``ready``: the write itself succeeds, so the operator only finds out by
watching dispatch ticks. Validating at the write boundary turns that silent
strand into an immediate refusal, using the dispatcher's own criterion
(``profiles.normalize_profile_name`` + ``profile_exists_here``).

Fail open: if the profile machinery or config cannot be read, the write is
allowed and dispatch remains the authority. ``kanban.external_assignees`` lists
lanes served by another host sharing the board; those are accepted here even
though this host never spawns them.
"""

from __future__ import annotations

from typing import Any, Optional

ASSIGNMENT_REFUSAL = (
    "unknown assignee {assignee!r}: no Hermes profile exists on this host "
    "(and no profiles_run_elsewhere marker). Dispatch would record it as "
    "skipped_nonspawnable and the card would stay in 'ready'. Nothing was "
    "written. Fix: create the profile, or list the name in "
    "kanban.external_assignees if another host serves that lane."
)


def _external_assignees(config: Any = None) -> Optional[set[str]]:
    """Normalized names from ``kanban.external_assignees``; ``None`` if unreadable."""
    if config is None:
        try:
            from hermes_cli.config import load_config

            config = load_config()
        except Exception:
            return None
    if not isinstance(config, dict):
        return None
    kanban = config.get("kanban")
    if not isinstance(kanban, dict):
        return set()
    raw = kanban.get("external_assignees")
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, (list, tuple, set)):
        return set()
    from hermes_cli.profiles import normalize_profile_name

    names: set[str] = set()
    for entry in raw:
        if not isinstance(entry, str):
            continue
        try:
            names.add(normalize_profile_name(entry))
        except ValueError:
            continue
    return names


def validate_assignee(assignee: Any, *, config: Any = None) -> Optional[str]:
    """Return a refusal message when *assignee* cannot be spawned, else ``None``.

    Blank/``None`` means "unassigned" and is allowed. Unknown profile machinery
    or config is treated as unknown rather than as a refusal (fail open).
    """
    if assignee is None:
        return None
    name = str(assignee).strip()
    if not name:
        return None
    try:
        from hermes_cli.profiles import normalize_profile_name

        canon = normalize_profile_name(name)
    except Exception:
        return None
    external = _external_assignees(config)
    if external is None or canon in external:
        return None
    try:
        from hermes_cli import profiles_run_elsewhere

        if profiles_run_elsewhere.profile_exists_here(canon):
            return None
    except Exception:
        return None
    return ASSIGNMENT_REFUSAL.format(assignee=name)
