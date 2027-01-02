#!/usr/bin/env bash
# Reinicia a unit de usuario hermes-gateway da frota Beesy e prova, na mesma execucao,
# que o processo novo subiu com o guard de PATH da frota ativo.
#
# Guard de cgroup: quando o processo atual roda DENTRO da unit alvo (cgroup terminando
# em /<unit>.service), `systemctl --user restart` mata o proprio runbook e o executor
# (KillMode=mixed + ExecStop/systemd_stop_mark/cgroup_cleanup + TimeoutStopSec=70) antes
# do smoke. Recusamos com exit 2 e ensinamos a rodar de unit transiente
# (systemd-run --user --collect ...). O restart de producao so acontece fora do cgroup.
#
# Seam de teste: o cgroup do processo atual e lido de GATEWAY_RESTART_SELFCGROUP quando
# a variavel existe (arquivo com uma ou mais linhas no formato de /proc/self/cgroup),
# senao de /proc/self/cgroup. Em CI nao ha gateway rodando, entao o guard so e exercitado
# por esse seam; em producao o /proc/self/cgroup real decide.
#
# Contrato do executor: /bin/bash gateway-restart.sh <flags>
#   (sem --dry-run e sem --smoke)  aplica: restart + espera active + provas + estado
#   --dry-run                      imprime o plano (plano: ...) sem mutar nada
#   --smoke                        so leitura e idempotente: revalida active + provas
#
# Exit: 0 ok, 2 precondicao/abort, 3 falha operacional (o executor dispara o rollback).
set -uo pipefail

DEFAULT_UNIT=hermes-gateway
DEFAULT_INSTALL_DIR=/home/beesy/.hermes/hermes-agent
DEFAULT_HERMES_HOME=/home/beesy/.hermes
DEFAULT_TIMEOUT_ESPERA=60
FLEET_HOME=/home/beesy/.hermes
GUARD_MODULE=tools/environments/fleet_guard_path.py

UNIT=$DEFAULT_UNIT
INSTALL_DIR=$DEFAULT_INSTALL_DIR
HERMES_HOME_DIR=$DEFAULT_HERMES_HOME
TIMEOUT_ESPERA=$DEFAULT_TIMEOUT_ESPERA
CARD=
DRY_RUN=0
SMOKE_MODE=0
PROFILE=${RUNBOOK_PROFILE:-}
STATE_PROFILE=${RUNBOOK_PROFILE:-prod}

MAINPID_ANTES=0
MAINPID_DEPOIS=0
ACTIVE_ENTER=
PATH_GATEWAY=
FLEET_GUARD_CHECK=
CGROUP_PATH=
CGROUP_PATHS=

# O --check precisa resolver o python3 do PATH (o dublê de teste intercepta). Os
# helpers internos (realpath/estado/recibo) usam o python do sistema para nao colidir
# com um python3 de venv/dubles no PATH.
if [ -x /usr/bin/python3 ]; then
  PY_INTERNAL=/usr/bin/python3
else
  PY_INTERNAL=python3
fi

log() { printf '%s\n' "$*" >&2; }
abort() { printf 'ABORT: %s\n' "$*" >&2; exit 2; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 3; }

usage() {
  cat <<'EOF'
Usage: gateway-restart.sh [--dry-run|--smoke] [flags]

Reinicia a unit de usuario do gateway da frota e prova que subiu + guard de PATH ativo.

Flags:
  --unit NOME            unit do user manager (default: hermes-gateway)
  --install-dir DIR      checkout vivo do Hermes, onde mora o modulo do guard
                         (default: /home/beesy/.hermes/hermes-agent)
  --hermes-home DIR      HERMES_HOME da frota (default: /home/beesy/.hermes)
  --timeout-espera SEG   segundos de espera por active (default: 60)
  --card ID              id do card, so para carimbar o recibo
  --dry-run              imprime o plano sem mutar nada
  --smoke                somente leitura e idempotente (revalida as provas)
EOF
}

need_value() {
  [ "$#" -ge 2 ] || abort "faltou valor para $1"
}

while [ "$#" -gt 0 ]; do
  opt=$1
  case $opt in
    --unit|--install-dir|--hermes-home|--timeout-espera|--card)
      need_value "$opt" "$@"
      val=$2
      case $opt in
        --unit) UNIT=$val ;;
        --install-dir) INSTALL_DIR=$val ;;
        --hermes-home) HERMES_HOME_DIR=$val ;;
        --timeout-espera) TIMEOUT_ESPERA=$val ;;
        --card) CARD=$val ;;
      esac
      shift 2
      continue
      ;;
    --dry-run) DRY_RUN=1; shift; continue ;;
    --smoke) SMOKE_MODE=1; shift; continue ;;
    --apply|apply) shift; continue ;;
    -h|--help) usage; exit 0 ;;
    *) abort "argumento desconhecido: $opt" ;;
  esac
done

[[ "$UNIT" =~ ^[A-Za-z0-9][A-Za-z0-9_.@-]{1,60}$ ]] || abort "unit invalida: $UNIT"
[[ "$TIMEOUT_ESPERA" =~ ^[0-9]{1,3}$ ]] || abort "timeout-espera invalido: $TIMEOUT_ESPERA"

prop() { printf '%s\n' "$1" | sed -n "s/^$2=//p" | head -n1; }
show_unit() { systemctl --user show "$UNIT" -p MainPID -p ActiveState -p ActiveEnterTimestamp 2>/dev/null || true; }

check_profile_guard() {
  local fleet home
  fleet=$("$PY_INTERNAL" -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "$FLEET_HOME") \
    || abort "nao resolvi realpath de $FLEET_HOME"
  home=$("$PY_INTERNAL" -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "$HERMES_HOME_DIR") \
    || abort "nao resolvi realpath de $HERMES_HOME_DIR"
  case $PROFILE in
    lab) [ "$home" != "$fleet" ] || abort "perfil lab recusa o home da frota ($fleet)" ;;
    prod) [ "$home" = "$fleet" ] || abort "perfil prod exige o home da frota ($fleet), veio $home" ;;
    '') : ;;
    *) abort "profile invalido: $PROFILE" ;;
  esac
}

read_self_cgroup() {
  local src
  if [ -n "${GATEWAY_RESTART_SELFCGROUP:-}" ]; then
    src=$GATEWAY_RESTART_SELFCGROUP
    [ -r "$src" ] || abort "GATEWAY_RESTART_SELFCGROUP ilegivel: $src"
  else
    src=/proc/self/cgroup
    [ -r "$src" ] || abort "cgroup do processo ilegivel: $src"
  fi
  CGROUP_PATHS=$(sed -n 's/^[^:]*::\(.*\)$/\1/p' "$src")
  CGROUP_PATH=$(printf '%s\n' "$CGROUP_PATHS" | grep -m1 . || true)
}

check_cgroup_guard() {
  local p
  read_self_cgroup
  while IFS= read -r p; do
    [ -n "$p" ] || continue
    case $p in
      *"/${UNIT}.service"|*"/${UNIT}.service/"*)
        printf 'ABORTADO: este processo roda dentro de %s.service (cgroup %s); o restart mataria o runbook e o executor. Rode de unit transiente: systemd-run --user --collect --unit=gw-restart-%s /usr/local/bin/runbook-exec ...\n' \
          "$UNIT" "$p" "$(date +%s)" >&2
        exit 2
        ;;
    esac
  done <<<"$CGROUP_PATHS"
}

preflight() {
  local mode=$1 ls
  check_profile_guard
  if [ "$mode" = apply ]; then
    check_cgroup_guard
  else
    read_self_cgroup
    log "cgroup medido: ${CGROUP_PATH:-<vazio>}"
  fi
  ls=$(systemctl --user show "$UNIT" -p LoadState 2>/dev/null || true)
  [ "$ls" = "LoadState=loaded" ] || abort "unit $UNIT nao existe no user manager (${ls:-sem resposta})"
  [ -f "$INSTALL_DIR/$GUARD_MODULE" ] \
    || abort "guard de PATH ausente: $INSTALL_DIR/$GUARD_MODULE"
}

measure_before() {
  local out
  out=$(show_unit)
  MAINPID_ANTES=$(prop "$out" MainPID)
  MAINPID_ANTES=${MAINPID_ANTES:-0}
}

wait_active() {
  local elapsed=0 active pid out
  while :; do
    active=$(systemctl --user is-active "$UNIT" 2>/dev/null || true)
    out=$(systemctl --user show "$UNIT" -p MainPID 2>/dev/null || true)
    pid=$(prop "$out" MainPID)
    pid=${pid:-0}
    if [ "$active" = "active" ] && [ "$pid" -gt 0 ] && [ "$pid" != "$MAINPID_ANTES" ]; then
      MAINPID_DEPOIS=$pid
      return 0
    fi
    if [ "$elapsed" -ge "$TIMEOUT_ESPERA" ]; then
      log "$(show_unit)"
      fail "timeout de ${TIMEOUT_ESPERA}s esperando active com MainPID novo (antes=$MAINPID_ANTES, agora=${pid:-0}, estado=${active:-?})"
    fi
    sleep 1
    elapsed=$((elapsed + 1))
  done
}

proof_fail() { printf 'FAIL: %s\n' "$1" >&2; exit 3; }

run_proofs() {
  local out active envfile gc_out rc PY_PROOF
  # A prova roda o modulo do guard com o python do venv do checkout: o PATH do executor
  # (PATH_ENV do runbook-exec) nao tem venv e /usr/bin/python3 nao carrega ruamel.yaml.
  # Resolvido aqui para respeitar o --install-dir.
  if [ -x "$INSTALL_DIR/.venv/bin/python3" ]; then
    PY_PROOF=$INSTALL_DIR/.venv/bin/python3
  else
    PY_PROOF=python3
  fi
  out=$(show_unit)
  log "$out"
  MAINPID_DEPOIS=$(prop "$out" MainPID)
  MAINPID_DEPOIS=${MAINPID_DEPOIS:-0}
  ACTIVE_ENTER=$(prop "$out" ActiveEnterTimestamp)
  active=$(prop "$out" ActiveState)
  [ "$active" = "active" ] || proof_fail "ActiveState=${active:-<vazio>} (esperado active)"
  [ "$MAINPID_DEPOIS" -gt 0 ] || proof_fail "MainPID=${MAINPID_DEPOIS:-0} (esperado > 0)"

  envfile=/proc/$MAINPID_DEPOIS/environ
  [ -r "$envfile" ] || proof_fail "nao li $envfile"
  PATH_GATEWAY=$(tr '\0' '\n' <"$envfile" | grep -m1 '^PATH=' || true)
  [ -n "$PATH_GATEWAY" ] || proof_fail "PATH ausente em $envfile"
  log "$PATH_GATEWAY"

  # PATH_GATEWAY guarda a linha "PATH=..." do /proc; o env recebe so o valor.
  gc_out=$( cd "$INSTALL_DIR" && env PATH="${PATH_GATEWAY#PATH=}" PYTHONPATH="$INSTALL_DIR" "$PY_PROOF" -m tools.environments.fleet_guard_path --check 2>&1 )
  rc=$?
  log "$gc_out"
  [ "$rc" -eq 0 ] || proof_fail "fleet_guard_path --check rc=$rc: $gc_out"
  FLEET_GUARD_CHECK=$(printf '%s\n' "$gc_out" | grep -m1 '^ok: ' || true)
  [ -n "$FLEET_GUARD_CHECK" ] || proof_fail "fleet_guard_path --check nao imprimiu ok: ($gc_out)"
}

write_state() {
  local sf
  sf=$HERMES_HOME_DIR/.state/gateway-restart.${STATE_PROFILE}.json
  mkdir -p "$HERMES_HOME_DIR/.state" || fail "nao criei $HERMES_HOME_DIR/.state"
  RUNBOOK_UNIT="$UNIT" RUNBOOK_MPA="$MAINPID_ANTES" RUNBOOK_MPD="$MAINPID_DEPOIS" \
  RUNBOOK_AE="$ACTIVE_ENTER" RUNBOOK_PATH="$PATH_GATEWAY" RUNBOOK_FGC="$FLEET_GUARD_CHECK" \
  RUNBOOK_CARD="$CARD" RUNBOOK_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  "$PY_INTERNAL" - "$sf" <<'PY'
import json
import os
import sys

data = {
    "unit": os.environ["RUNBOOK_UNIT"],
    "mainpid_antes": int(os.environ["RUNBOOK_MPA"] or 0),
    "mainpid_depois": int(os.environ["RUNBOOK_MPD"] or 0),
    "active_enter": os.environ["RUNBOOK_AE"],
    "path_do_gateway": os.environ["RUNBOOK_PATH"],
    "fleet_guard_check": os.environ["RUNBOOK_FGC"],
    "card": os.environ["RUNBOOK_CARD"],
    "at": os.environ["RUNBOOK_AT"],
}
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
    fh.write("\n")
PY
}

emit_json() {
  RUNBOOK_VERDICT="${1:-ok}" RUNBOOK_MPA="$MAINPID_ANTES" RUNBOOK_MPD="$MAINPID_DEPOIS" \
  RUNBOOK_PATH="$PATH_GATEWAY" RUNBOOK_FGC="$FLEET_GUARD_CHECK" RUNBOOK_CARD="$CARD" \
  "$PY_INTERNAL" - <<'PY'
import json
import os

data = {
    "runbook": "gateway-restart",
    "verdict": os.environ["RUNBOOK_VERDICT"],
    "mainpid_antes": int(os.environ["RUNBOOK_MPA"] or 0),
    "mainpid_depois": int(os.environ["RUNBOOK_MPD"] or 0),
    "path_do_gateway": os.environ["RUNBOOK_PATH"],
    "fleet_guard_check": os.environ["RUNBOOK_FGC"],
    "card": os.environ["RUNBOOK_CARD"],
}
print(json.dumps(data, ensure_ascii=False))
PY
}

do_apply() {
  preflight apply
  measure_before
  log "antes: MainPID=$MAINPID_ANTES"
  systemctl --user restart "$UNIT" || fail "systemctl --user restart $UNIT falhou"
  wait_active
  run_proofs
  write_state
  log "APLICADO: MainPID $MAINPID_ANTES -> $MAINPID_DEPOIS"
  emit_json ok
}

do_dry_run() {
  preflight dry
  measure_before
  printf 'plano: unit=%s\n' "$UNIT"
  printf 'plano: mainpid_atual=%s\n' "${MAINPID_ANTES:-0}"
  printf 'plano: cgroup=%s\n' "${CGROUP_PATH:-<vazio>}"
  printf 'plano: fleet_guard_path=%s\n' "$INSTALL_DIR/$GUARD_MODULE"
  printf 'plano: 1. systemctl --user restart %s\n' "$UNIT"
  printf 'plano: 2. aguarda active + MainPID novo por ate %ss\n' "$TIMEOUT_ESPERA"
  printf 'plano: 3. provas: show MainPID/ActiveState, PATH de /proc/<pid>/environ, fleet_guard_path --check\n'
  log "DRY-RUN: nada foi mutado"
  exit 0
}

smoke_fail() { printf 'SMOKE FAIL: %s\n' "$1" >&2; exit 3; }

do_smoke() {
  local active pid out sf want
  active=$(systemctl --user is-active "$UNIT" 2>/dev/null || true)
  [ "$active" = "active" ] || smoke_fail "is-active=${active:-<vazio>} (esperado active)"
  out=$(systemctl --user show "$UNIT" -p MainPID 2>/dev/null || true)
  pid=$(prop "$out" MainPID)
  pid=${pid:-0}
  [ "$pid" -gt 0 ] || smoke_fail "MainPID=${pid:-0} (esperado > 0)"
  sf=$HERMES_HOME_DIR/.state/gateway-restart.${STATE_PROFILE}.json
  if [ -f "$sf" ]; then
    want=$("$PY_INTERNAL" -c 'import json,sys;print(json.load(open(sys.argv[1],encoding="utf-8")).get("mainpid_depois",""))' "$sf" 2>/dev/null || true)
    if [ -n "$want" ] && [ "$want" != "$pid" ]; then
      smoke_fail "MainPID=$pid != mainpid_depois=$want do estado $sf"
    fi
  else
    log "smoke sem estado ($sf ausente): seguindo so com as provas"
  fi
  run_proofs
  printf 'SMOKE OK\n'
}

if [ "$SMOKE_MODE" -eq 1 ]; then
  do_smoke
  exit 0
fi

if [ "$DRY_RUN" -eq 1 ]; then
  do_dry_run
fi

do_apply
