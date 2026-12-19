#!/usr/bin/env python3
"""Reject bee-run work reports committed to the repository.

``bee-run`` writes ``result.md`` at the root of the clone it works in, and the
harness' ``git add -A`` used to stage it with the change.  The report then
entered history (#101) and every later PR overwrote the previous run's report
(MGRSEAT, #119).  ``.gitignore`` keeps the file out of an accidental ``git add
-A``, but not out of ``git add -f``; this check is the blocking boundary at CI.

Unlike ``check_profile_archive_boundary.py``, this judges Git's index, not the
filesystem: a local report is expected, a tracked one is the bug.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

_RUN_REPORT_PATHS = ("result.md",)


def find_tracked_run_reports(root: Path) -> list[str]:
    """Return tracked run reports at the checkout root, exactly by name."""
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"repository root is not a directory: {root}")

    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--full-name"],
        capture_output=True,
    )
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(stderr)

    tracked = result.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    return sorted(path for path in tracked if path in _RUN_REPORT_PATHS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reject bee-run work reports committed to the repository."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="repository root to inspect (default: current directory)",
    )
    args = parser.parse_args(argv)

    try:
        offenders = find_tracked_run_reports(args.root)
    except ValueError as exc:
        parser.error(str(exc))
    except RuntimeError as exc:
        print(f"::error::git ls-files failed: {exc}")
        return 2

    if not offenders:
        print("No bee-run work reports are tracked.")
        return 0

    print(f"::error::{len(offenders)} bee-run work report(s) are tracked in git.")
    for path in offenders:
        print(f"  {path}")
    for path in offenders:
        print(f"git rm --cached {path} and keep the rule in .gitignore.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
