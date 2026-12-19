"""GitHub CLI resolution that never lets a fleet PATH shim decide it.

The worker PATH starts with the bot shim (`~/.hermes/frota/bin/gh`), which refuses with exit 2 when
`GH_TOKEN` is empty. Callers that only read GitHub state resolve the real binary by absolute install
dir first and fall back to PATH last, so the answer does not depend on PATH order.
"""

from __future__ import annotations

from hermes_platform.resolver.core import LookupContext, Resolution, locate_command


def locate_github_cli(known_dirs: tuple[str, ...] = ()) -> Resolution:
    """Absolute ``gh`` when one is installed, else the ambient PATH lookup.

    ``LookupContext(path="")`` makes the first lookup skip PATH entirely, so only the known install
    dirs are probed; the fallback is the unchanged ambient PATH resolution.
    """
    absolute = locate_command("gh", LookupContext(path=""), known_dirs=known_dirs)
    return absolute if absolute.command else locate_command("gh")


def github_cli_command(known_dirs: tuple[str, ...] = (), default: str = "gh") -> str:
    """Absolute ``gh`` when one exists, else ``default`` (the ambient PATH lookup, unchanged)."""
    command = locate_github_cli(known_dirs=known_dirs).command
    return command[0] if command else default
