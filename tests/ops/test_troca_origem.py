"""Behaviour contracts for ops/runbooks/troca-origem*.sh.

The scripts run as the executor does: ``/bin/bash <script> <flags>`` with cwd in
the workdir and a minimal env. The fork/upstream are local bare repos and the
Hermes binary is a fake that records every call, so the tests exercise the real
git/update/pause/resume/kanban/hooks contract without network or production.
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
RUNBOOK = RUNBOOK_DIR / "troca-origem.sh"
ROLLBACK = RUNBOOK_DIR / "troca-origem-rollback.sh"
APPLY_MANIFEST = RUNBOOK_DIR / "troca-origem.runbook.yaml"
ROLLBACK_MANIFEST = RUNBOOK_DIR / "troca-origem-rollback.runbook.yaml"

TAG = "v0.23.5"
SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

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

FAKE_HERMES = r"""#!/usr/bin/env bash
set -uo pipefail
calls=${FAKE_CALLS_LOG:-/dev/null}
printf '%s\n' "$*" >> "$calls"
install=$(cd "$(dirname "$0")/../.." && pwd)
hermes_home=${HERMES_HOME:-$HOME/.hermes}
cmd=${1:-}
[ $# -gt 0 ] && shift || true
case $cmd in
  --version)
    printf 'Hermes Agent v0.23.5 (2026.9.24) stable local a428f5344f77\n'
    exit 0
    ;;
  pause)
    mkdir -p "$hermes_home"
    : > "$hermes_home/ESTOP"
    printf 'Hermes paused\n'
    exit 0
    ;;
  resume)
    rm -f "$hermes_home/ESTOP"
    printf 'Hermes resumed\n'
    exit 0
    ;;
  update)
    branch=main
    set_channel=
    while [ $# -gt 0 ]; do
      case $1 in
        --branch) branch=$2; shift 2 ;;
        --set-channel) set_channel=$2; shift 2 ;;
        *) shift ;;
      esac
    done
    if [ -n "$set_channel" ]; then
      printf 'channel=%s\n' "$set_channel"
      exit 0
    fi
    url=$(git -C "$install" remote get-url origin) || exit 1
    git -C "$install" fetch --tags "$url" "$branch" >/dev/null 2>&1 || exit 1
    git -C "$install" reset --hard FETCH_HEAD >/dev/null 2>&1 || exit 1
    printf 'Updated to %s\n' "$(git -C "$install" rev-parse --short HEAD)"
    exit 0
    ;;
  kanban)
    if [ -n "${HERMES_DELEGATED_CHILD_CONTEXT:-}" ] \
       || [ -n "${HERMES_KANBAN_DB:-}" ] || [ -n "${HERMES_KANBAN_BOARD:-}" ] \
       || [ -n "${HERMES_KANBAN_TASK:-}" ] || [ -n "${HERMES_KANBAN_WORKSPACE:-}" ] \
       || [ -n "${HERMES_KANBAN_WORKSPACES_ROOT:-}" ] || [ -n "${HERMES_KANBAN_BRANCH:-}" ]; then
      printf 'kanban: delegate_task child contexts cannot mutate Kanban tasks via the CLI\n' >&2
      exit 3
    fi
    board=
    while [ $# -gt 0 ] && [ "$1" = "--board" ]; do board=$2; shift 2; done
    kanban_home=${HERMES_KANBAN_HOME:-$hermes_home}
    store=${FAKE_KANBAN_STORE:-$kanban_home/tasks.list}
    sub=${1:-}
    [ $# -gt 0 ] && shift || true
    case $sub in
      boards)
        action=${1:-}
        [ $# -gt 0 ] && shift || true
        if [ "$action" = "create" ]; then
          mkdir -p "$kanban_home/boards/$board"
        fi
        printf "Board '%s' ready.\n" "${1:-$board}"
        exit 0
        ;;
      create)
        title=${1:-}
        contract=
        while [ $# -gt 0 ]; do
          case $1 in
            --completion-contract) contract=$2; shift 2 ;;
            *) shift ;;
          esac
        done
        if [ "$contract" = "owner/repo" ]; then
          printf "kanban: 'OWNER/REPO' is the documentation placeholder, not a repo.\n" >&2
          exit 2
        fi
        mkdir -p "$(dirname "$store")"
        printf '%s\n' "$title" >> "$store"
        printf 'Created t_deadbeef  (ready, assignee=-)\n'
        exit 0
        ;;
      list)
        if [ ! -d "$kanban_home/boards/$board" ]; then
          printf "kanban: board '%s' does not exist. Create it with \`hermes kanban boards create %s\`.\n" \
            "$board" "$board" >&2
          exit 1
        fi
        [ -f "$store" ] && cat "$store"
        exit 0
        ;;
      complete)
        printf 'cannot complete %s (unknown id or terminal state)\n' "${1:-t_deadbeef}" >&2
        exit 1
        ;;
      show)
        printf '{"task":{"id":"%s","status":"ready","last_failure_error":"PR acceptance missing: Supply metadata.published_pr matching the persisted completion contract."}}\n' "${1:-t_deadbeef}"
        exit 0
        ;;
      *) exit 0 ;;
    esac
    ;;
  hooks)
    if [ -n "${HERMES_DELEGATED_CHILD_CONTEXT:-}" ] \
       || [ -n "${HERMES_KANBAN_DB:-}" ] || [ -n "${HERMES_KANBAN_BOARD:-}" ] \
       || [ -n "${HERMES_KANBAN_TASK:-}" ] || [ -n "${HERMES_KANBAN_WORKSPACE:-}" ] \
       || [ -n "${HERMES_KANBAN_WORKSPACES_ROOT:-}" ] || [ -n "${HERMES_KANBAN_BRANCH:-}" ]; then
      printf 'hooks: delegate_task child contexts cannot mutate via the CLI\n' >&2
      exit 3
    fi
    sub=${1:-}
    [ $# -gt 0 ] && shift || true
    event=${1:-}
    [ $# -gt 0 ] && shift || true
    if [ "$event" = "pre_llm_call" ]; then
      printf 'No shell hooks configured for event: pre_llm_call\n'
      exit 0
    fi
    config=$hermes_home/config.yaml
    count=0
    if [ -f "$config" ]; then
      while IFS= read -r line; do
        case $line in *"- command:"*) count=$((count+1));; esac
      done < "$config"
    fi
    printf "Firing %s hook(s) for event '%s':\n" "$count" "$event"
    if [ -f "$config" ]; then
      while IFS= read -r line; do
        case $line in
          *"- command:"*)
            path=${line#*"- command:"}
            path=${path#"${path%%[![:space:]]*}"}
            path=${path%"${path##*[![:space:]]}"}
            out=$("$path" 2>&1)
            rc=$?
            printf '  -> %s (exit=%s)\n' "$path" "$rc"
            [ -n "$out" ] && printf '      stdout: %s\n' "$out"
            case $out in
              *'"action"'*) printf '      parsed (Hermes wire shape): %s\n' "$out" ;;
              *) printf '      parsed: <none - hook contributed nothing to the dispatcher>\n' ;;
            esac
            ;;
        esac
      done < "$config"
    fi
    exit 0
    ;;
  *) exit 0 ;;
esac
"""


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", SYSTEM_PATH),
        "HOME": os.environ.get("HOME", "/tmp"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
    }
    cmd = [
        "git",
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.com",
        "-c",
        "commit.gpgsign=false",
        *args,
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} falhou: {proc.stderr}")
    return proc


def _run_env(fleet: SimpleNamespace) -> dict[str, str]:
    return {
        "PATH": SYSTEM_PATH,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "HOME": str(fleet.exec_home),
        "RUNBOOK_PROFILE": "lab",
        "FAKE_CALLS_LOG": str(fleet.calls),
        "FAKE_KANBAN_STORE": str(fleet.root / "kanban-tasks.list"),
        "GIT_TERMINAL_PROMPT": "0",
    }


# Ambiente herdado de um worker/agente: contexto delegado + pinos do dispatcher.
# O Kanban CLI recusa mutacao nele, e o pino aponta para o board de producao.
DIRTY_DISPATCHER_ENV = {
    "HERMES_DELEGATED_CHILD_CONTEXT": "/home/beesy/.hermes",
    "HERMES_KANBAN_DB": "/home/beesy/.hermes/kanban/tasks.db",
    "HERMES_KANBAN_BOARD": "b-production",
    "HERMES_KANBAN_TASK": "t_production",
    "HERMES_KANBAN_WORKSPACE": "/home/beesy/.hermes/work/ws",
    "HERMES_KANBAN_WORKSPACES_ROOT": "/home/beesy/.hermes/work",
    "HERMES_KANBAN_BRANCH": "kanban/production",
}


def _run(
    script: Path,
    args: list[str],
    fleet: SimpleNamespace,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = _run_env(fleet)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        ["/bin/bash", str(script), *args],
        cwd=str(fleet.root),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def _apply_args(fleet: SimpleNamespace, pin: str | None = None) -> list[str]:
    return [
        "--install-dir",
        str(fleet.install),
        "--hermes-home",
        str(fleet.home),
        "--state-dir",
        str(fleet.state),
        "--profile",
        "lab",
        "--fork-url",
        str(fleet.fork),
        "--pin",
        pin or fleet.pin,
    ]


def _rollback_args(fleet: SimpleNamespace, expect: str | None = None) -> list[str]:
    return [
        "--install-dir",
        str(fleet.install),
        "--hermes-home",
        str(fleet.home),
        "--state-dir",
        str(fleet.state),
        "--profile",
        "lab",
        "--tag",
        TAG,
        "--expect-commit",
        expect or fleet.expect,
        "--upstream-url",
        str(fleet.upstream),
    ]


def _count_updates(fleet: SimpleNamespace) -> int:
    return sum(
        1 for line in fleet.calls.read_text().splitlines() if line.startswith("update")
    )


@pytest.fixture
def fleet(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "fleet"
    root.mkdir()
    calls = root / "calls.log"
    calls.write_text("")
    exec_home = root / "exec-home"
    exec_home.mkdir()

    seed = root / "seed"
    seed.mkdir()
    _git("init", "-q", "-b", "main", cwd=seed)
    bin_dir = seed / ".hermes" / "bin"
    bin_dir.mkdir(parents=True)
    fake = bin_dir / "hermes"
    fake.write_text(FAKE_HERMES)
    fake.chmod(0o755)
    (seed / "README").write_text("base\n")
    _git("add", "-A", cwd=seed)
    _git("commit", "-q", "-m", "base", cwd=seed)
    base = _git("rev-parse", "HEAD", cwd=seed).stdout.strip()

    upstream = root / "upstream.git"
    _git("init", "-q", "--bare", "--initial-branch=main", str(upstream), cwd=root)
    _git("remote", "add", "origin", str(upstream), cwd=seed)
    _git("push", "-q", "-u", "origin", "main", cwd=seed)

    (seed / "UPSTREAM").write_text("upstream\n")
    _git("add", "-A", cwd=seed)
    _git("commit", "-q", "-m", "stable", cwd=seed)
    _git("tag", TAG, cwd=seed)
    _git("push", "-q", "origin", "main", "--tags", cwd=seed)
    expect = _git("rev-parse", "HEAD", cwd=seed).stdout.strip()

    fork = root / "fork.git"
    _git("init", "-q", "--bare", "--initial-branch=main", str(fork), cwd=root)
    _git("checkout", "-q", "-b", "forkwork", base, cwd=seed)
    (seed / "FORK").write_text("fork\n")
    _git("add", "-A", cwd=seed)
    _git("commit", "-q", "-m", "pin", cwd=seed)
    _git("push", "-q", str(fork), "forkwork:main", cwd=seed)
    _git("push", "-q", str(fork), "forkwork:refs/heads/release/v0.23.5.1", cwd=seed)
    pin = _git("rev-parse", "HEAD", cwd=seed).stdout.strip()
    _git("checkout", "-q", "main", cwd=seed)

    install = root / "install"
    _git("clone", "-q", str(upstream), str(install), cwd=root)
    home = root / "hermes-home"
    home.mkdir()
    (home / "config.yaml").write_text("model: {}\n")
    state = root / "state"

    return SimpleNamespace(
        root=root,
        calls=calls,
        exec_home=exec_home,
        install=install,
        home=home,
        state=state,
        upstream=upstream,
        fork=fork,
        pin=pin,
        expect=expect,
    )


def _load_manifest(path: Path) -> dict:
    return YAML(typ="safe").load(path.read_text(encoding="utf-8"))


def test_dry_run_plans_without_mutating(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--dry-run", "--apply", *_apply_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert "DRY-RUN" in proc.stdout
    origin = _git("remote", "get-url", "origin", cwd=fleet.install).stdout.strip()
    assert origin == str(fleet.upstream)
    assert not (fleet.home / "ESTOP").exists()
    assert not (fleet.state / "troca-origem.lab.json").exists()
    assert _count_updates(fleet) == 0


def test_dry_run_alone_is_apply_preview(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--dry-run", *_apply_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert "PLANO DE TROCA DE ORIGEM" in proc.stdout
    assert "DRY-RUN" in proc.stdout
    origin = _git("remote", "get-url", "origin", cwd=fleet.install).stdout.strip()
    assert origin == str(fleet.upstream)
    assert not (fleet.home / "ESTOP").exists()
    assert not (fleet.state / "troca-origem.lab.json").exists()
    assert _count_updates(fleet) == 0


def test_apply_plan_does_not_claim_resume(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--dry-run", *_apply_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert "sem hermes resume aqui" in proc.stdout
    assert "hermes resume no fim" not in proc.stdout


def test_pin_mismatch_aborts_before_mutating(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--apply", *_apply_args(fleet, pin="0" * 40)], fleet)
    assert proc.returncode == 2, proc.stderr
    assert "pin divergente" in proc.stderr
    origin = _git("remote", "get-url", "origin", cwd=fleet.install).stdout.strip()
    assert origin == str(fleet.upstream)
    assert not (fleet.home / "ESTOP").exists()
    assert _count_updates(fleet) == 0


def test_default_uses_release_branch_for_pin_check_and_update(
    fleet: SimpleNamespace,
) -> None:
    # A main do fork diverge do pin; so o ref de release casa. Se o pin-check
    # olhasse main, abortaria. Assim provamos que o default e release/v0.23.5.1.
    _git(
        "push",
        "-q",
        str(fleet.fork),
        f"+{fleet.expect}:refs/heads/main",
        cwd=fleet.install,
    )
    proc = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert "APPLY OK" in proc.stdout
    calls = fleet.calls.read_text()
    assert "update --yes --branch release/v0.23.5.1" in calls
    assert "update --yes --branch main\n" not in calls
    state = json.loads((fleet.state / "troca-origem.lab.json").read_text())
    assert state["branch"] == "release/v0.23.5.1"
    head = _git("rev-parse", "HEAD", cwd=fleet.install).stdout.strip()
    assert head == fleet.pin


def test_explicit_main_branch_is_honoured(fleet: SimpleNamespace) -> None:
    proc = _run(
        RUNBOOK, ["--apply", "--branch", "main", *_apply_args(fleet)], fleet
    )
    assert proc.returncode == 0, proc.stderr
    assert "update --yes --branch main\n" in fleet.calls.read_text()
    state = json.loads((fleet.state / "troca-origem.lab.json").read_text())
    assert state["branch"] == "main"


def test_pin_mismatch_on_release_ref_aborts_without_mutating(
    fleet: SimpleNamespace,
) -> None:
    head_before = _git("rev-parse", "HEAD", cwd=fleet.install).stdout.strip()
    # Avanca so o ref de release para um commit diferente do pin.
    _git(
        "push",
        "-q",
        str(fleet.fork),
        f"+{fleet.expect}:refs/heads/release/v0.23.5.1",
        cwd=fleet.install,
    )
    proc = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert proc.returncode == 2, proc.stderr
    assert "pin divergente" in proc.stderr
    assert "release/v0.23.5.1" in proc.stderr
    assert _git("rev-parse", "HEAD", cwd=fleet.install).stdout.strip() == head_before
    origin = _git("remote", "get-url", "origin", cwd=fleet.install).stdout.strip()
    assert origin == str(fleet.upstream)
    assert not (fleet.home / "ESTOP").exists()
    assert not (fleet.state / "troca-origem.lab.json").exists()
    assert _count_updates(fleet) == 0


@pytest.mark.parametrize("bad", ["-x", "a b", "foo/../bar"])
def test_invalid_branch_aborts(fleet: SimpleNamespace, bad: str) -> None:
    proc = _run(
        RUNBOOK, ["--apply", "--branch", bad, *_apply_args(fleet)], fleet
    )
    assert proc.returncode == 2, proc.stderr
    assert "--branch invalido" in proc.stderr
    assert _count_updates(fleet) == 0
    assert not (fleet.state / "troca-origem.lab.json").exists()


def test_lab_refuses_fleet_home(fleet: SimpleNamespace) -> None:
    args = [
        "--dry-run",
        "--apply",
        "--install-dir",
        str(fleet.install),
        "--hermes-home",
        "/home/beesy/.hermes",
        "--state-dir",
        str(fleet.state),
        "--profile",
        "lab",
        "--fork-url",
        str(fleet.fork),
        "--pin",
        fleet.pin,
    ]
    proc = _run(RUNBOOK, args, fleet)
    assert proc.returncode == 2, proc.stderr
    assert "lab nao pode usar o home da frota" in proc.stderr


def test_apply_then_idempotent(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert "APPLY OK" in proc.stdout
    assert "FROTA PAUSADA" in proc.stdout
    origin = _git("remote", "get-url", "origin", cwd=fleet.install).stdout.strip()
    head = _git("rev-parse", "HEAD", cwd=fleet.install).stdout.strip()
    assert origin == str(fleet.fork)
    assert head == fleet.pin
    assert (fleet.home / "ESTOP").exists()
    state = json.loads((fleet.state / "troca-origem.lab.json").read_text())
    assert state["phase"] == "applied"
    assert state["pin"] == fleet.pin
    assert state["head_after"] == fleet.pin
    assert state["paused"] is True
    assert state["script_sha256"] == hashlib.sha256(RUNBOOK.read_bytes()).hexdigest()
    assert _count_updates(fleet) == 1

    again = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert again.returncode == 0, again.stderr
    assert "idempotente" in again.stdout
    assert _count_updates(fleet) == 1


def test_idempotent_apply_rejects_edited_script(fleet: SimpleNamespace) -> None:
    applied = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert applied.returncode == 0, applied.stderr
    state_path = fleet.state / "troca-origem.lab.json"
    state = json.loads(state_path.read_text())
    state["script_sha256"] = "0" * 64
    state_path.write_text(json.dumps(state))
    before = _count_updates(fleet)

    again = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert again.returncode == 2, again.stderr
    assert "diverge do estado" in again.stderr
    assert _count_updates(fleet) == before


def test_idempotent_apply_rejects_state_without_script_sha256(fleet: SimpleNamespace) -> None:
    applied = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert applied.returncode == 0, applied.stderr
    state_path = fleet.state / "troca-origem.lab.json"
    state = json.loads(state_path.read_text())
    state.pop("script_sha256", None)
    state_path.write_text(json.dumps(state))
    before = _count_updates(fleet)

    again = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert again.returncode == 2, again.stderr
    assert "estado sem script_sha256" in again.stderr
    assert _count_updates(fleet) == before


def test_smoke_rejects_state_without_script_sha256(fleet: SimpleNamespace) -> None:
    applied = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert applied.returncode == 0, applied.stderr
    state_path = fleet.state / "troca-origem.lab.json"
    state = json.loads(state_path.read_text())
    state.pop("script_sha256", None)
    state_path.write_text(json.dumps(state))
    before = fleet.calls.read_text()

    proc = _run(
        RUNBOOK,
        [
            "--smoke",
            "--install-dir",
            str(fleet.install),
            "--hermes-home",
            str(fleet.home),
            "--state-dir",
            str(fleet.state),
            "--profile",
            "lab",
        ],
        fleet,
    )
    assert proc.returncode == 2, proc.stderr
    assert "estado sem script_sha256" in proc.stderr
    assert fleet.calls.read_text() == before


def test_smoke_requires_state(fleet: SimpleNamespace) -> None:
    proc = _run(
        RUNBOOK,
        ["--smoke", "--state-dir", str(fleet.state), "--profile", "lab"],
        fleet,
    )
    assert proc.returncode == 2, proc.stderr
    assert "estado ausente" in proc.stderr


def test_smoke_paused_and_after_resume(fleet: SimpleNamespace) -> None:
    applied = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert applied.returncode == 0, applied.stderr

    preview = _run(
        RUNBOOK,
        [
            "--smoke",
            "--dry-run",
            "--install-dir",
            str(fleet.install),
            "--hermes-home",
            str(fleet.home),
            "--state-dir",
            str(fleet.state),
            "--profile",
            "lab",
        ],
        fleet,
    )
    assert preview.returncode == 0, preview.stderr
    assert "PLANO DE SMOKE" in preview.stdout
    assert not (fleet.state / "kanban-smoke").exists()

    smoke = _run(
        RUNBOOK,
        [
            "--smoke",
            "--install-dir",
            str(fleet.install),
            "--hermes-home",
            str(fleet.home),
            "--state-dir",
            str(fleet.state),
            "--profile",
            "lab",
        ],
        fleet,
        extra_env=DIRTY_DISPATCHER_ENV,
    )
    assert smoke.returncode == 0, smoke.stderr
    assert smoke.stdout.strip().splitlines()[-1] == "SMOKE OK"
    calls = fleet.calls.read_text()
    assert "kanban --board smoke boards create smoke" in calls
    assert (
        "kanban --board smoke create probe placeholder "
        "--completion-contract owner/repo"
    ) in calls
    assert "hooks test pre_tool_call --for-tool terminal" in calls
    tasks = (fleet.root / "kanban-tasks.list").read_text().splitlines()
    assert tasks == ["probe pr"]

    resumed = _run(
        RUNBOOK,
        [
            "--resume",
            "--install-dir",
            str(fleet.install),
            "--hermes-home",
            str(fleet.home),
            "--state-dir",
            str(fleet.state),
            "--profile",
            "lab",
        ],
        fleet,
        extra_env=DIRTY_DISPATCHER_ENV,
    )
    assert resumed.returncode == 0, resumed.stderr
    assert "RESUME OK" in resumed.stdout
    assert not (fleet.home / "ESTOP").exists()

    after = _run(
        RUNBOOK,
        [
            "--smoke",
            "--install-dir",
            str(fleet.install),
            "--hermes-home",
            str(fleet.home),
            "--state-dir",
            str(fleet.state),
            "--profile",
            "lab",
        ],
        fleet,
    )
    assert after.returncode == 0, after.stderr
    assert after.stdout.strip().splitlines()[-1] == "SMOKE OK"
    assert "hooks test pre_llm_call" in fleet.calls.read_text()


def test_resume_smoke_passes_with_cold_state(fleet: SimpleNamespace) -> None:
    applied = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert applied.returncode == 0, applied.stderr
    assert (fleet.home / "ESTOP").exists()
    # Estado frio: o apply nao cria os dirs do smoke; so o resume os encontra vazios.
    assert not (fleet.state / "kanban-smoke").exists()
    assert not (fleet.state / "hooks-smoke").exists()

    resumed = _run(
        RUNBOOK,
        [
            "--resume",
            "--install-dir",
            str(fleet.install),
            "--hermes-home",
            str(fleet.home),
            "--state-dir",
            str(fleet.state),
            "--profile",
            "lab",
        ],
        fleet,
        extra_env=DIRTY_DISPATCHER_ENV,
    )
    assert resumed.returncode == 0, resumed.stderr
    assert "RESUME OK" in resumed.stdout
    lines = fleet.calls.read_text().splitlines()
    assert "kanban --board smoke boards create smoke" in lines
    assert "kanban --board smoke list" in lines
    assert lines.index("kanban --board smoke boards create smoke") < lines.index(
        "kanban --board smoke list"
    )


def test_rollback_dry_run_plan_documents_force_checkout(
    fleet: SimpleNamespace,
) -> None:
    applied = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert applied.returncode == 0, applied.stderr
    proc = _run(ROLLBACK, ["--dry-run", *_rollback_args(fleet)], fleet)
    assert proc.returncode == 0, proc.stderr
    assert "checkout --force --detach" in proc.stdout
    assert "descartadas" in proc.stdout


def test_rollback_restores_upstream_and_is_idempotent(fleet: SimpleNamespace) -> None:
    applied = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert applied.returncode == 0, applied.stderr
    before = _count_updates(fleet)

    rolled = _run(
        ROLLBACK, _rollback_args(fleet), fleet, extra_env=DIRTY_DISPATCHER_ENV
    )
    assert rolled.returncode == 0, rolled.stderr
    assert "ROLLBACK OK" in rolled.stdout
    assert not (fleet.home / "ESTOP").exists()
    origin = _git("remote", "get-url", "origin", cwd=fleet.install).stdout.strip()
    head = _git("rev-parse", "HEAD", cwd=fleet.install).stdout.strip()
    assert origin == str(fleet.upstream)
    assert head == fleet.expect
    assert _count_updates(fleet) == before + 1
    calls = fleet.calls.read_text()
    assert "pm repair" in calls
    assert "update --set-channel stable" in calls
    state = json.loads((fleet.state / "troca-origem.lab.json").read_text())
    assert state["phase"] == "rolled-back"
    assert state["origin"] == str(fleet.upstream)

    again = _run(ROLLBACK, _rollback_args(fleet), fleet)
    assert again.returncode == 0, again.stderr
    assert "ROLLBACK JA APLICADO" in again.stdout
    assert _count_updates(fleet) == before + 1


def test_rollback_aborts_when_tag_is_not_expect_commit(
    fleet: SimpleNamespace,
) -> None:
    applied = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert applied.returncode == 0, applied.stderr
    calls_before = _count_updates(fleet)
    head_before = _git("rev-parse", "HEAD", cwd=fleet.install).stdout.strip()

    bogus = "1" * 40
    proc = _run(ROLLBACK, _rollback_args(fleet, expect=bogus), fleet)
    assert proc.returncode == 2, proc.stderr
    assert "HEAD/origin/worktree intactos" in proc.stderr
    origin = _git("remote", "get-url", "origin", cwd=fleet.install).stdout.strip()
    head = _git("rev-parse", "HEAD", cwd=fleet.install).stdout.strip()
    assert origin == str(fleet.fork)
    assert head == head_before == fleet.pin
    assert _count_updates(fleet) == calls_before
    assert "pm repair" not in fleet.calls.read_text()
    state = json.loads((fleet.state / "troca-origem.lab.json").read_text())
    assert state["phase"] == "applied"


def test_rollback_already_applied_with_pending_estop_resumes(
    fleet: SimpleNamespace,
) -> None:
    applied = _run(RUNBOOK, ["--apply", *_apply_args(fleet)], fleet)
    assert applied.returncode == 0, applied.stderr
    assert (fleet.home / "ESTOP").exists()

    _git("remote", "set-url", "origin", str(fleet.upstream), cwd=fleet.install)
    _git("reset", "--hard", fleet.expect, cwd=fleet.install)
    assert (fleet.home / "ESTOP").exists()
    before = _count_updates(fleet)

    again = _run(ROLLBACK, _rollback_args(fleet), fleet)
    assert again.returncode == 0, again.stderr
    assert "ROLLBACK JA APLICADO" in again.stdout
    assert "RESUME OK" in again.stdout
    assert not (fleet.home / "ESTOP").exists()
    assert _count_updates(fleet) == before


def test_scripts_never_force_update_or_full_backup() -> None:
    for script in (RUNBOOK, ROLLBACK):
        text = script.read_text(encoding="utf-8")
        assert re.search(r"\bupdate\b[^\n]*--force", text) is None
        assert "--backup full" not in text


@pytest.mark.parametrize(
    ("manifest", "name"),
    [(APPLY_MANIFEST, "troca-origem"), (ROLLBACK_MANIFEST, "troca-origem-rollback")],
)
def test_manifest_schema(manifest: Path, name: str) -> None:
    data = _load_manifest(manifest)
    assert data["name"] == name
    assert set(data) <= MANIFEST_FIELDS
    assert re.fullmatch(r"[0-9a-f]{64}", data["sha256"])
    for spec in (data.get("args") or {}).values():
        assert set(spec) <= ARG_FIELDS
        assert spec["kind"] in {"switch", "value"}
        assert spec["flag"].startswith("--")
        if "pattern" in spec:
            re.compile(spec["pattern"])
    for code, verdict in (data.get("exit_codes") or {}).items():
        assert str(code).isdigit()
        assert verdict in VERDICTS
        if int(code) != 0:
            assert verdict != "ok"
    assert data["smoke"]
    for step in data["smoke"]:
        assert step["type"] in {"cmd", "http"}
        if step["type"] == "cmd":
            assert step["argv"]
            if "expect_stdout" in step:
                re.compile(step["expect_stdout"])


def test_manifest_sha_matches_script() -> None:
    for manifest, script in (
        (APPLY_MANIFEST, RUNBOOK),
        (ROLLBACK_MANIFEST, ROLLBACK),
    ):
        data = _load_manifest(manifest)
        digest = hashlib.sha256(script.read_bytes()).hexdigest()
        assert data["sha256"] == digest, (
            f"{manifest.name} desatualizado: rode sha256sum {script}"
        )


def test_apply_manifest_rollback_target_exists() -> None:
    data = _load_manifest(APPLY_MANIFEST)
    target = data["rollback"]["runbook"]
    assert (RUNBOOK_DIR / f"{target}.sh").is_file()
    assert (RUNBOOK_DIR / f"{target}.runbook.yaml").is_file()
    assert "rollback" not in _load_manifest(ROLLBACK_MANIFEST)


def test_smoke_argv_targets_existing_script() -> None:
    for manifest in (APPLY_MANIFEST, ROLLBACK_MANIFEST):
        for step in _load_manifest(manifest)["smoke"]:
            argv = step["argv"]
            assert argv[0] == "/bin/bash"
            assert (REPO_ROOT / argv[1]).is_file(), argv[1]
