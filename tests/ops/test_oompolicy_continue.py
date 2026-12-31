"""Behaviour contracts for ops/runbooks/oompolicy-continue*.sh.

The scripts run exactly as the executor runs them: ``/bin/bash <script> <flags>``
with a minimal env. There is no real systemd, no sudo and no network: a fake
``systemctl`` in front of ``PATH`` answers ``--user show`` (single unit and the
``'*'`` glob) from files in ``FAKE_SYSCTL_DIR``, computes ``OOMPolicy`` from the
drop-in's presence, and records every verb it is called with. A failed proof is
forced through ``oompolicy_after_stop``; a pending reload of another unit through
``units``. The scripts never emit a mutating verb, so the recorded verb log is the
contract that no ``restart``/``start``/``stop``/``kill`` path exists.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from ruamel.yaml import YAML

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNBOOK_DIR = REPO_ROOT / "ops" / "runbooks"
RUNBOOK = RUNBOOK_DIR / "oompolicy-continue.sh"
ROLLBACK = RUNBOOK_DIR / "oompolicy-continue-rollback.sh"
APPLY_MANIFEST = RUNBOOK_DIR / "oompolicy-continue.runbook.yaml"
ROLLBACK_MANIFEST = RUNBOOK_DIR / "oompolicy-continue-rollback.runbook.yaml"

SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
UNIT = "hermes-gateway"
MAINPID = 3718572
NRESTARTS = 1
MARKER = "# gerenciado por ops/runbooks/oompolicy-continue.sh — nao edite a mao"
DROPIN_LINES = [MARKER, "[Service]", "OOMPolicy=continue"]

MANIFEST_FIELDS = {
    "name",
    "description",
    "sha256",
    "timeout_s",
    "args",
    "exit_codes",
    "smoke",
    "rollback",
}
ARG_FIELDS = {"flag", "required", "kind", "pattern", "default"}
VERDICTS = {"ok", "aborted", "recovered", "unrecovered"}
FORBIDDEN_VERBS = {
    "restart",
    "start",
    "stop",
    "try-restart",
    "kill",
    "reload-or-restart",
    "isolate",
}

# The runbooks drive `systemctl --user show hermes-gateway ...` through a stub; the
# live-system guard treats that argv as a gateway lookalike, so declare the marker
# (the test reaps its own stub children and never touches real systemd).
pytestmark = pytest.mark.spawns_gateway_lookalike

FAKE_SYSTEMCTL = """#!/usr/bin/env bash
set -uo pipefail
D="$FAKE_SYSCTL_DIR"
verb=${1:-}
if [ "$verb" = "--user" ]; then
  shift
  verb=${1:-}
fi
[ "$#" -gt 0 ] && shift
printf '%s\\n' "$verb" >> "$D/verbs"
case $verb in
  show)
    unit=${1:-}
    [ "$#" -gt 0 ] && shift
    if [ "$unit" = "*" ]; then
      printf 'Id=%s.service\\nNeedDaemonReload=no\\n' "${FAKE_UNIT:-hermes-gateway}"
      if [ -f "$D/units" ]; then
        while IFS='=' read -r id need; do
          [ -n "$id" ] || continue
          printf '\\nId=%s\\nNeedDaemonReload=%s\\n' "$id" "$need"
        done < "$D/units"
      fi
      exit 0
    fi
    keys=()
    while [ "$#" -gt 0 ]; do
      case "$1" in
        -p) keys+=("${2:-}"); shift 2 ;;
        --no-pager) shift ;;
        *) keys+=("$1"); shift ;;
      esac
    done
    oom=$(cat "$D/oompolicy" 2>/dev/null || echo stop)
    if [ -f "$FAKE_DROPIN" ]; then oom=continue; fi
    if [ -f "$D/oompolicy_after_stop" ] && [ "$(cat "$D/reloads" 2>/dev/null || echo 0)" -gt 0 ]; then
      oom=$(cat "$D/oompolicy_after_stop")
    fi
    for k in "${keys[@]}"; do
      case "$k" in
        LoadState) printf 'LoadState=%s\\n' "$(cat "$D/loadstate" 2>/dev/null || echo loaded)" ;;
        ActiveState) printf 'ActiveState=%s\\n' "$(cat "$D/active" 2>/dev/null || echo active)" ;;
        MainPID) printf 'MainPID=%s\\n' "$(cat "$D/mainpid" 2>/dev/null || echo 0)" ;;
        NRestarts) printf 'NRestarts=%s\\n' "$(cat "$D/nrestarts" 2>/dev/null || echo 0)" ;;
        OOMPolicy) printf 'OOMPolicy=%s\\n' "$oom" ;;
        DropInPaths)
          paths=$(cat "$D/dropins" 2>/dev/null || true)
          if [ -f "$FAKE_DROPIN" ]; then paths="$paths $FAKE_DROPIN"; fi
          printf 'DropInPaths=%s\\n' "${paths# }"
          ;;
        FragmentPath) printf 'FragmentPath=%s/%s\\n' "$D" "$unit" ;;
        NeedDaemonReload) printf 'NeedDaemonReload=no\\n' ;;
      esac
    done
    ;;
  daemon-reload)
    n=$(( $(cat "$D/reloads" 2>/dev/null || echo 0) + 1 ))
    printf '%s\\n' "$n" > "$D/reloads"
    ;;
esac
exit 0
"""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _last_json(proc: subprocess.CompletedProcess[str]) -> dict:
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert lines, f"stdout vazio: {proc.stderr}"
    return json.loads(lines[-1])


def _load_manifest(path: Path) -> dict:
    return YAML(typ="safe").load(path.read_text(encoding="utf-8"))


@pytest.fixture
def fleet(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "fleet"
    root.mkdir()

    bin_dir = root / "bin"
    bin_dir.mkdir()
    systemctl = bin_dir / "systemctl"
    systemctl.write_text(FAKE_SYSTEMCTL)
    systemctl.chmod(0o755)

    sysctl = root / "sysctl"
    sysctl.mkdir()

    dropin_dir = root / "dropins"
    unit_dir = dropin_dir / f"{UNIT}.service.d"
    unit_dir.mkdir(parents=True)
    neighbor1 = unit_dir / "10-neighbor.conf"
    neighbor1.write_text("[Service]\nNice=5\n")
    neighbor2 = unit_dir / "20-other.conf"
    neighbor2.write_text("[Service]\nRestartSec=1\n")
    dropin = unit_dir / "oompolicy.conf"

    state = root / "state"
    state.mkdir()
    exec_home = root / "exec-home"
    exec_home.mkdir()

    fleet_ns = SimpleNamespace(
        root=root,
        bin=bin_dir,
        sysctl=sysctl,
        dropin_dir=dropin_dir,
        dropin=dropin,
        state=state,
        exec_home=exec_home,
        neighbor1=neighbor1,
        neighbor2=neighbor2,
        state_file=state / "oompolicy-continue.lab.json",
    )
    _reset(fleet_ns)
    return fleet_ns


def _reset(fleet: SimpleNamespace) -> None:
    (fleet.sysctl / "mainpid").write_text(f"{MAINPID}\n")
    (fleet.sysctl / "nrestarts").write_text(f"{NRESTARTS}\n")
    (fleet.sysctl / "active").write_text("active\n")
    (fleet.sysctl / "loadstate").write_text("loaded\n")
    (fleet.sysctl / "oompolicy").write_text("stop\n")
    (fleet.sysctl / "dropins").write_text(f"{fleet.neighbor1} {fleet.neighbor2}\n")
    for name in ("verbs", "reloads", "units", "oompolicy_after_stop"):
        p = fleet.sysctl / name
        if p.exists():
            p.unlink()
    if fleet.dropin.exists():
        fleet.dropin.unlink()


def _env(fleet: SimpleNamespace, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        "PATH": f"{fleet.bin}:{SYSTEM_PATH}",
        "HOME": str(fleet.exec_home),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "RUNBOOK_PROFILE": "lab",
        "FAKE_SYSCTL_DIR": str(fleet.sysctl),
        "FAKE_DROPIN": str(fleet.dropin),
        "FAKE_UNIT": UNIT,
    }
    if extra:
        env.update(extra)
    return env


def _run(
    script: Path,
    args: list[str],
    fleet: SimpleNamespace,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(script), *args],
        cwd=str(fleet.root),
        env=_env(fleet, extra_env),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _args(fleet: SimpleNamespace, *extra: str) -> list[str]:
    return [
        "--unit",
        UNIT,
        "--dropin-dir",
        str(fleet.dropin_dir),
        "--state-dir",
        str(fleet.state),
        *extra,
    ]


def _verbs(fleet: SimpleNamespace) -> list[str]:
    path = fleet.sysctl / "verbs"
    if not path.exists():
        return []
    return [ln for ln in path.read_text().splitlines() if ln]


def _reloads(fleet: SimpleNamespace) -> int:
    path = fleet.sysctl / "reloads"
    if not path.exists():
        return 0
    return int(path.read_text().strip())


def _state(fleet: SimpleNamespace, profile: str = "lab") -> dict:
    return json.loads((fleet.state / f"oompolicy-continue.{profile}.json").read_text())


@pytest.mark.parametrize(
    ("manifest", "name", "has_rollback"),
    [
        (APPLY_MANIFEST, "oompolicy-continue", True),
        (ROLLBACK_MANIFEST, "oompolicy-continue-rollback", False),
    ],
)
def test_manifest_schema(manifest: Path, name: str, has_rollback: bool) -> None:
    data = _load_manifest(manifest)
    expected_fields = MANIFEST_FIELDS if has_rollback else MANIFEST_FIELDS - {"rollback"}
    assert set(data) == expected_fields
    assert data["name"] == name
    assert isinstance(data["description"], str) and data["description"].strip()
    assert isinstance(data["timeout_s"], int) and 0 < data["timeout_s"] <= 1800
    assert re.fullmatch(r"[0-9a-f]{64}", data["sha256"])
    args = data.get("args") or {}
    assert args
    for spec in args.values():
        assert set(spec) <= ARG_FIELDS
        assert spec["kind"] in {"switch", "value"}
        assert spec["flag"].startswith("--")
        if "pattern" in spec:
            re.compile(spec["pattern"])
    if has_rollback:
        assert args["unit"]["pattern"] == r"^[A-Za-z0-9][A-Za-z0-9_.@-]{1,60}$"
    else:
        assert args["esperado"]["pattern"] == r"^(stop|continue|signal|kill)$"
    codes = data.get("exit_codes") or {}
    assert codes.get("0") == "ok"
    assert codes.get("2") == "aborted"
    assert "3" not in {str(k) for k in codes}
    for code, verdict in codes.items():
        assert str(code).isdigit()
        assert verdict in VERDICTS
    smoke = data["smoke"]
    assert isinstance(smoke, list) and smoke
    for step in smoke:
        assert step["type"] == "cmd"
        assert step["argv"][0] == "/bin/bash"
        assert step["argv"][1] == f"ops/runbooks/{name}.sh"
        assert step["expect_stdout"] == "^SMOKE OK$"
        assert step["timeout_s"] == 60


def test_manifest_sha_matches_script() -> None:
    for manifest, script in ((APPLY_MANIFEST, RUNBOOK), (ROLLBACK_MANIFEST, ROLLBACK)):
        data = _load_manifest(manifest)
        assert data["sha256"] == _sha256(script), (
            f"{manifest.name} desatualizado: rode sha256sum {script}"
        )


def test_rollback_target_exists() -> None:
    target = _load_manifest(APPLY_MANIFEST)["rollback"]["runbook"]
    assert target == "oompolicy-continue-rollback"
    assert (RUNBOOK_DIR / f"{target}.sh").is_file()
    assert (RUNBOOK_DIR / f"{target}.runbook.yaml").is_file()


def test_dry_run_plans_and_does_not_mutate(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--dry-run", *_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert "plano:" in proc.stdout
    data = _last_json(proc)
    assert data["dry_run"] is True
    assert data["verdict"] == "ok"
    assert not fleet.dropin.exists()
    assert _reloads(fleet) == 0
    assert not fleet.state_file.exists()


def test_apply_green_writes_dropin_reloads_once_and_records_state(
    fleet: SimpleNamespace,
) -> None:
    proc = _run(RUNBOOK, _args(fleet), fleet)
    assert proc.returncode == 0, proc.stderr
    content = fleet.dropin.read_text()
    assert content.splitlines() == DROPIN_LINES
    assert content.endswith("\n")
    assert _reloads(fleet) == 1
    data = _last_json(proc)
    assert data["runbook"] == "oompolicy-continue"
    assert data["verdict"] == "ok"
    assert data["unit"] == UNIT
    assert data["oompolicy"] == "continue"
    assert data["mainpid"] == MAINPID
    assert data["nrestarts"] == NRESTARTS
    assert data["dropin"] == str(fleet.dropin)
    assert data["dry_run"] is False
    state = _state(fleet)
    assert state["script_sha256"] == _sha256(RUNBOOK)
    assert state["unit"] == UNIT
    assert state["dropin_path"] == str(fleet.dropin)
    assert state["oompolicy_antes"] == "stop"
    assert state["oompolicy_depois"] == "continue"
    assert state["mainpid_antes"] == MAINPID
    assert state["mainpid_depois"] == MAINPID
    assert state["nrestarts_antes"] == NRESTARTS
    assert state["nrestarts_depois"] == NRESTARTS
    assert state["dropin_paths_antes"] == [str(fleet.neighbor1), str(fleet.neighbor2)]


def test_apply_never_calls_a_mutating_systemctl_verb(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, _args(fleet), fleet)
    assert proc.returncode == 0, proc.stderr
    verbs = _verbs(fleet)
    assert set(verbs) <= {"show", "daemon-reload"}, verbs
    assert FORBIDDEN_VERBS.isdisjoint(verbs), verbs


def test_pending_reload_of_another_unit_aborts(fleet: SimpleNamespace) -> None:
    (fleet.sysctl / "units").write_text("other.service=yes\n")
    proc = _run(RUNBOOK, _args(fleet), fleet)
    assert proc.returncode == 2, proc.stderr
    assert "other.service" in proc.stderr
    assert not fleet.dropin.exists()
    assert _reloads(fleet) == 0
    assert not fleet.state_file.exists()


def test_existing_dropin_without_marker_aborts_and_stays_intact(
    fleet: SimpleNamespace,
) -> None:
    fleet.dropin.write_text("[Service]\nOOMPolicy=continue\n")
    before = fleet.dropin.read_bytes()
    proc = _run(RUNBOOK, _args(fleet), fleet)
    assert proc.returncode == 2, proc.stderr
    assert "sem o marcador" in proc.stderr
    assert fleet.dropin.read_bytes() == before
    assert _reloads(fleet) == 0


def test_second_apply_is_idempotent(fleet: SimpleNamespace) -> None:
    first = _run(RUNBOOK, _args(fleet), fleet)
    assert first.returncode == 0, first.stderr
    mtime = fleet.dropin.stat().st_mtime_ns
    second = _run(RUNBOOK, _args(fleet), fleet)
    assert second.returncode == 0, second.stderr
    assert _last_json(second)["verdict"] == "ok"
    assert fleet.dropin.stat().st_mtime_ns == mtime
    assert _reloads(fleet) == 1
    assert "ja aplicado" in second.stderr


def test_failed_proof_exits_3_and_leaves_state(fleet: SimpleNamespace) -> None:
    (fleet.sysctl / "oompolicy_after_stop").write_text("stop\n")
    proc = _run(RUNBOOK, _args(fleet), fleet)
    assert proc.returncode == 3, proc.stderr
    assert "OOMPolicy=stop" in proc.stderr
    assert fleet.state_file.exists()
    state = _state(fleet)
    assert state["oompolicy_depois"] is None
    assert state["mainpid_depois"] is None


def test_smoke_green_prints_smoke_ok_last(fleet: SimpleNamespace) -> None:
    applied = _run(RUNBOOK, _args(fleet), fleet)
    assert applied.returncode == 0, applied.stderr
    proc = _run(RUNBOOK, ["--smoke", *_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().splitlines()[-1] == "SMOKE OK"


def test_smoke_without_state_fails(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--smoke", *_args(fleet)], fleet)
    assert proc.returncode == 3
    assert "SMOKE FAIL" in proc.stdout + proc.stderr


def test_smoke_rejects_state_from_another_script(fleet: SimpleNamespace) -> None:
    applied = _run(RUNBOOK, _args(fleet), fleet)
    assert applied.returncode == 0, applied.stderr
    state = _state(fleet)
    state["script_sha256"] = "0" * 64
    fleet.state_file.write_text(json.dumps(state))
    proc = _run(RUNBOOK, ["--smoke", *_args(fleet)], fleet)
    assert proc.returncode == 3
    assert "script_sha256" in proc.stderr


def test_rollback_removes_only_our_dropin_and_proves_restored_policy(
    fleet: SimpleNamespace,
) -> None:
    applied = _run(RUNBOOK, _args(fleet), fleet)
    assert applied.returncode == 0, applied.stderr
    proc = _run(ROLLBACK, _args(fleet), fleet)
    assert proc.returncode == 0, proc.stderr
    assert not fleet.dropin.exists()
    assert fleet.neighbor1.exists() and fleet.neighbor2.exists()
    assert _reloads(fleet) == 2
    data = _last_json(proc)
    assert data["runbook"] == "oompolicy-continue-rollback"
    assert data["verdict"] == "ok"
    assert data["mainpid"] == MAINPID
    assert not fleet.state_file.exists()
    assert list(fleet.state.glob("oompolicy-continue.*.rolled-back.*.json"))


def test_rollback_without_marker_aborts_and_deletes_nothing(fleet: SimpleNamespace) -> None:
    fleet.dropin.write_text("[Service]\nOOMPolicy=continue\n")
    before = fleet.dropin.read_bytes()
    proc = _run(ROLLBACK, _args(fleet), fleet)
    assert proc.returncode == 2, proc.stderr
    assert "sem o marcador" in proc.stderr
    assert fleet.dropin.read_bytes() == before
    assert _reloads(fleet) == 0


def test_rollback_with_nothing_applied_is_noop(fleet: SimpleNamespace) -> None:
    proc = _run(ROLLBACK, _args(fleet), fleet)
    assert proc.returncode == 0, proc.stderr
    assert "ROLLBACK JA APLICADO" in proc.stdout
    assert _last_json(proc)["verdict"] == "ok"
    assert _reloads(fleet) == 0


def test_profile_lab_refuses_live_directories(fleet: SimpleNamespace) -> None:
    live_dropin = _run(
        RUNBOOK,
        [
            "--unit",
            UNIT,
            "--dropin-dir",
            "/home/beesy/.config/systemd/user",
            "--state-dir",
            str(fleet.state),
        ],
        fleet,
    )
    assert live_dropin.returncode == 2, live_dropin.stderr
    assert "lab recusa caminho vivo" in live_dropin.stderr
    live_state = _run(
        RUNBOOK,
        [
            "--unit",
            UNIT,
            "--dropin-dir",
            str(fleet.dropin_dir),
            "--state-dir",
            "/home/beesy/.hermes/.state",
        ],
        fleet,
    )
    assert live_state.returncode == 2, live_state.stderr
    assert "lab recusa caminho vivo" in live_state.stderr
    assert not fleet.dropin.exists()
    assert _reloads(fleet) == 0


def test_profile_prod_requires_dropin_under_fleet_config(fleet: SimpleNamespace) -> None:
    proc = _run(
        RUNBOOK,
        _args(fleet),
        fleet,
        extra_env={"RUNBOOK_PROFILE": "prod"},
    )
    assert proc.returncode == 2, proc.stderr
    assert "prod exige" in proc.stderr
    assert not fleet.dropin.exists()
    assert _reloads(fleet) == 0


def test_both_scripts_are_valid_bash() -> None:
    for script in (RUNBOOK, ROLLBACK):
        proc = subprocess.run(
            ["/bin/bash", "-n", str(script)], capture_output=True, text=True, check=False
        )
        assert proc.returncode == 0, f"{script}: {proc.stderr}"
