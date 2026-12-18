"""Behaviour contracts for ops/runbooks/gateway-restart*.sh.

The scripts run as the executor does: ``/bin/bash <script> <flags>`` with a minimal
env. There is no real systemd, no sudo and no network: a fake ``systemctl`` in front
of ``PATH`` answers ``--user show`` / ``is-active`` and records ``restart``/``start``
transitions, and a fake ``python3`` answers the ``fleet_guard_path --check`` (the
guard is the only thing that resolves ``python3`` from ``PATH``; the scripts' internal
helpers use ``/usr/bin/python3``). The unit's ``MainPID`` is one of two ``sleep``
processes kept alive with a marker in ``PATH`` so the ``/proc/<pid>/environ`` proof can
match the receipt. The cgroup guard is exercised through ``GATEWAY_RESTART_SELFCGROUP``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from ruamel.yaml import YAML

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNBOOK_DIR = REPO_ROOT / "ops" / "runbooks"
RUNBOOK = RUNBOOK_DIR / "gateway-restart.sh"
ROLLBACK = RUNBOOK_DIR / "gateway-restart-rollback.sh"
APPLY_MANIFEST = RUNBOOK_DIR / "gateway-restart.runbook.yaml"
ROLLBACK_MANIFEST = RUNBOOK_DIR / "gateway-restart-rollback.runbook.yaml"

SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
UNIT = "hermes-gateway"
CGROUP_LINE = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/hermes-gateway.service"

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

# The runbooks wrap `systemctl --user restart/start hermes-gateway`; the live-system
# guard reads that argv as a gateway spawn. Every test here drives a stub unit through
# a fake `systemctl` on PATH and reaps its own `sleep` children, so the marker applies.
pytestmark = pytest.mark.spawns_gateway_lookalike

FAKE_SYSTEMCTL = """#!/usr/bin/env bash
set -uo pipefail
D="$FAKE_SYSCTL_DIR"
cmd=${2:-}
case "$cmd" in
  show)
    shift 3
    while [ "$#" -gt 0 ]; do
      case "$1" in
        -p) key=${2:-}; shift 2 ;;
        *) key=$1; shift ;;
      esac
      case "$key" in
        LoadState) printf 'LoadState=loaded\\n' ;;
        MainPID) printf 'MainPID=%s\\n' "$(cat "$D/mainpid" 2>/dev/null || echo 0)" ;;
        ActiveState) printf 'ActiveState=%s\\n' "$(cat "$D/active" 2>/dev/null || echo inactive)" ;;
        ActiveEnterTimestamp) printf 'ActiveEnterTimestamp=Thu 2026-12-18 23:00:00 UTC\\n' ;;
      esac
    done
    ;;
  is-active)
    a=$(cat "$D/active" 2>/dev/null || echo inactive)
    printf '%s\\n' "$a"
    [ "$a" = active ] && exit 0 || exit 3
    ;;
  restart|start)
    printf '%s\\n' "$cmd" >> "$D/transitions"
    if [ -f "$D/nextpid" ]; then
      cat "$D/nextpid" > "$D/mainpid"
    fi
    echo active > "$D/active"
    ;;
esac
exit 0
"""

FAKE_PYTHON = """#!/usr/bin/env bash
if [ -n "${PROOF_RECORD:-}" ]; then
  {
    printf 'self=%s\\n' "$0"
    printf 'PATH=%s\\n' "${PATH:-}"
  } >> "$PROOF_RECORD"
fi
if [ -f "${CHECK_FAIL_SENTINEL:-/nonexistent}" ]; then
  echo "FALHA: frota/bin/gh fora do primeiro lugar (test)" >&2
  exit 1
fi
echo "ok: frota/bin/gh em primeiro (test)"
exit 0
"""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _last_json(proc: subprocess.CompletedProcess[str]) -> dict:
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert lines, f"stdout vazio: {proc.stderr}"
    return json.loads(lines[-1])


def _spawn_sleep(path_env: str) -> subprocess.Popen:
    env = {"PATH": path_env, "HOME": "/tmp", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
    return subprocess.Popen(["/bin/sleep", "300"], env=env)


@pytest.fixture
def fleet(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "fleet"
    root.mkdir()

    install = root / "install"
    (install / "tools" / "environments").mkdir(parents=True)
    (install / "tools" / "environments" / "fleet_guard_path.py").write_text("# fake guard\n")

    venv_bin = install / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    venv_python = venv_bin / "python3"
    venv_python.write_text(FAKE_PYTHON)
    venv_python.chmod(0o755)

    home = root / "hermes-home"
    home.mkdir()

    exec_home = root / "exec-home"
    exec_home.mkdir()

    bin_dir = root / "bin"
    bin_dir.mkdir()
    systemctl = bin_dir / "systemctl"
    systemctl.write_text(FAKE_SYSTEMCTL)
    systemctl.chmod(0o755)
    python3 = bin_dir / "python3"
    python3.write_text(FAKE_PYTHON)
    python3.chmod(0o755)

    sysctl_dir = root / "sysctl"
    sysctl_dir.mkdir()

    # O PATH do gateway dublê carrega o marcador e o bin/ do teste: assim a prova
    # enxerga o python3 de fallback (sem .venv) e o PATH medido é distinguível.
    marker_path = f"{root}/wrapper-marker:{bin_dir}:{SYSTEM_PATH}"
    sleep_a = _spawn_sleep(marker_path)
    sleep_b = _spawn_sleep(marker_path)

    fleet_ns = SimpleNamespace(
        root=root,
        install=install,
        venv_python=venv_python,
        home=home,
        exec_home=exec_home,
        bin=bin_dir,
        sysctl=sysctl_dir,
        sleep_a=sleep_a,
        sleep_b=sleep_b,
        marker=str(root / "wrapper-marker"),
        check_fail=root / "check-fail.sentinel",
        selftest_cgroup=root / "self.cgroup",
        proof_record=root / "proof-record.log",
    )
    _reset(fleet_ns, active="inactive", mainpid=sleep_a.pid, nextpid=sleep_b.pid)
    try:
        yield fleet_ns
    finally:
        for proc in (sleep_a, sleep_b):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


def _reset(fleet: SimpleNamespace, *, active: str, mainpid: int, nextpid: int) -> None:
    (fleet.sysctl / "mainpid").write_text(f"{mainpid}\n")
    (fleet.sysctl / "nextpid").write_text(f"{nextpid}\n")
    (fleet.sysctl / "active").write_text(f"{active}\n")
    transitions = fleet.sysctl / "transitions"
    if transitions.exists():
        transitions.unlink()
    if fleet.check_fail.exists():
        fleet.check_fail.unlink()
    if fleet.proof_record.exists():
        fleet.proof_record.unlink()


def _env(fleet: SimpleNamespace, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        "PATH": f"{fleet.bin}:{SYSTEM_PATH}",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "HOME": str(fleet.exec_home),
        "RUNBOOK_PROFILE": "lab",
        "FAKE_SYSCTL_DIR": str(fleet.sysctl),
        "CHECK_FAIL_SENTINEL": str(fleet.check_fail),
        "PROOF_RECORD": str(fleet.proof_record),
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
        "--install-dir",
        str(fleet.install),
        "--hermes-home",
        str(fleet.home),
        "--timeout-espera",
        "5",
        *extra,
    ]


def _proof_record(fleet: SimpleNamespace) -> dict[str, str]:
    if not fleet.proof_record.exists():
        return {}
    data: dict[str, str] = {}
    for line in fleet.proof_record.read_text().splitlines():
        key, _, value = line.partition("=")
        data[key] = value
    return data


def _proc_path_value(pid: int) -> str:
    raw = Path(f"/proc/{pid}/environ").read_bytes()
    for entry in raw.split(b"\0"):
        if entry.startswith(b"PATH="):
            return entry[len(b"PATH=") :].decode()
    raise AssertionError(f"PATH ausente em /proc/{pid}/environ")


def _transitions(fleet: SimpleNamespace) -> list[str]:
    path = fleet.sysctl / "transitions"
    if not path.exists():
        return []
    return [ln for ln in path.read_text().splitlines() if ln]


def _load_manifest(path: Path) -> dict:
    return YAML(typ="safe").load(path.read_text(encoding="utf-8"))


def test_dry_run_plans_and_does_not_restart(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--dry-run", *_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert "plano: unit=hermes-gateway" in proc.stdout
    assert "plano:" in proc.stdout
    assert "restart" not in _transitions(fleet)
    assert "start" not in _transitions(fleet)


def test_apply_green_receipt_and_proofs(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--apply", *_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    data = _last_json(proc)
    assert data["runbook"] == "gateway-restart"
    assert data["verdict"] == "ok"
    assert data["mainpid_antes"] == fleet.sleep_a.pid
    assert data["mainpid_depois"] == fleet.sleep_b.pid
    assert data["fleet_guard_check"].startswith("ok: ")
    assert fleet.marker in data["path_do_gateway"]
    assert "restart" in _transitions(fleet)


def test_proof_uses_checkout_venv(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--apply", *_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert _proof_record(fleet)["self"] == str(fleet.venv_python)


def test_proof_falls_back_to_path_python_without_venv(fleet: SimpleNamespace) -> None:
    shutil.rmtree(fleet.install / ".venv")
    proc = _run(RUNBOOK, ["--apply", *_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert _proof_record(fleet)["self"] == str(fleet.bin / "python3")


def test_proof_gets_gateway_path_not_script_path(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--apply", *_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    record = _proof_record(fleet)
    assert record["PATH"] == _proc_path_value(fleet.sleep_b.pid)
    assert record["PATH"] != _env(fleet)["PATH"]


def test_rollback_proof_uses_checkout_venv(fleet: SimpleNamespace) -> None:
    _reset(fleet, active="inactive", mainpid=0, nextpid=fleet.sleep_b.pid)
    proc = _run(ROLLBACK, _args(fleet), fleet)
    assert proc.returncode == 0, proc.stderr
    assert _proof_record(fleet)["self"] == str(fleet.venv_python)


def test_smoke_green_prints_smoke_ok(fleet: SimpleNamespace) -> None:
    applied = _run(RUNBOOK, ["--apply", *_args(fleet)], fleet)
    assert applied.returncode == 0, applied.stderr
    proc = _run(RUNBOOK, ["--smoke", *_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().splitlines()[-1] == "SMOKE OK"


def test_cgroup_guard_aborts_inside_target_unit(fleet: SimpleNamespace) -> None:
    fleet.selftest_cgroup.write_text(CGROUP_LINE + "\n")
    proc = _run(
        RUNBOOK,
        ["--apply", *_args(fleet)],
        fleet,
        extra_env={"GATEWAY_RESTART_SELFCGROUP": str(fleet.selftest_cgroup)},
    )
    assert proc.returncode == 2, proc.stderr
    assert "ABORTADO" in proc.stderr
    assert "systemd-run --user" in proc.stderr
    assert "hermes-gateway.service" in proc.stderr
    assert "restart" not in _transitions(fleet)


def test_check_failure_exits_3(fleet: SimpleNamespace) -> None:
    fleet.check_fail.write_text("fail\n")
    proc = _run(RUNBOOK, ["--apply", *_args(fleet)], fleet)
    assert proc.returncode == 3, proc.stderr
    assert "FAIL: fleet_guard_path --check rc=" in proc.stderr


def test_rollback_noop_when_already_active(fleet: SimpleNamespace) -> None:
    _reset(fleet, active="active", mainpid=fleet.sleep_b.pid, nextpid=fleet.sleep_b.pid)
    proc = _run(ROLLBACK, _args(fleet), fleet)
    assert proc.returncode == 0, proc.stderr
    assert "ROLLBACK JA APLICADO" in proc.stdout
    assert "start" not in _transitions(fleet)


def test_rollback_starts_stopped_unit(fleet: SimpleNamespace) -> None:
    _reset(fleet, active="inactive", mainpid=0, nextpid=fleet.sleep_b.pid)
    proc = _run(ROLLBACK, _args(fleet), fleet)
    assert proc.returncode == 0, proc.stderr
    assert "start" in _transitions(fleet)
    assert "ROLLBACK OK" in proc.stdout


@pytest.mark.parametrize(
    ("manifest", "name"),
    [(APPLY_MANIFEST, "gateway-restart"), (ROLLBACK_MANIFEST, "gateway-restart-rollback")],
)
def test_manifest_schema(manifest: Path, name: str) -> None:
    data = _load_manifest(manifest)
    assert data["name"] == name
    assert set(data) <= MANIFEST_FIELDS
    assert isinstance(data["timeout_s"], int) and data["timeout_s"] <= 1800
    assert re.fullmatch(r"[0-9a-f]{64}", data["sha256"])
    args = data.get("args") or {}
    assert args
    for spec in args.values():
        assert set(spec) <= ARG_FIELDS
        assert spec["kind"] in {"switch", "value"}
        assert spec["flag"].startswith("--")
        if "pattern" in spec:
            re.compile(spec["pattern"])
    codes = data.get("exit_codes") or {}
    for code, verdict in codes.items():
        assert str(code).isdigit()
        assert verdict in VERDICTS
        if int(code) != 0:
            assert verdict != "ok"
    assert data["smoke"]
    for step in data["smoke"]:
        assert step["type"] in {"cmd", "http"}
        if step["type"] == "http":
            assert re.match(r"^https?://", step["url"])
            assert isinstance(step["expect"], int) and 100 <= step["expect"] <= 599
            if "{{port}}" in step["url"]:
                assert "port" in args
        else:
            assert step["argv"]
            if "expect_stdout" in step:
                re.compile(step["expect_stdout"])
    if name == "gateway-restart":
        assert data["rollback"]["runbook"] == "gateway-restart-rollback"
    else:
        assert "rollback" not in data


def test_manifest_sha_matches_script() -> None:
    for manifest, script in ((APPLY_MANIFEST, RUNBOOK), (ROLLBACK_MANIFEST, ROLLBACK)):
        data = _load_manifest(manifest)
        assert data["sha256"] == _sha256(script), (
            f"{manifest.name} desatualizado: rode sha256sum {script}"
        )


def test_rollback_target_exists() -> None:
    target = _load_manifest(APPLY_MANIFEST)["rollback"]["runbook"]
    assert (RUNBOOK_DIR / f"{target}.sh").is_file()
    assert (RUNBOOK_DIR / f"{target}.runbook.yaml").is_file()
