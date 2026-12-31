#!/usr/bin/env bash
# Desfaz o oompolicy-continue: remove SO o drop-in criado por aquele roteiro e
# aplica com `systemctl --user daemon-reload`. A unit continua no mesmo processo
# (MainPID e NRestarts inalterados). A unit nao e reiniciada.
#
# Idempotente: sem estado de ida e sem o drop-in, imprime ROLLBACK JA APLICADO e
# sai 0 sem chamar daemon-reload.
#
# Contrato do executor: /bin/bash oompolicy-continue-rollback.sh <flags>
#   (sem --dry-run e sem --smoke)  remove o drop-in + daemon-reload + provas
#   --dry-run                      imprime o plano (plano: ...) sem mutar nada
#   --smoke                        somente leitura: revalida o esperado
#
# Exit: 0 ok, 2 precondicao/abort, 3 falha operacional.
set -uo pipefail

DEFAULT_UNIT=hermes-gateway
DEFAULT_HERMES_HOME=/home/beesy/.hermes
FLEET_CONFIG=/home/beesy/.config
FLEET_HOME=/home/beesy/.hermes
MARKER='# gerenciado por ops/runbooks/oompolicy-continue.sh — nao edite a mao'

UNIT=$DEFAULT_UNIT
DROPIN_DIR="${XDG_CONFIG_HOME:-${HOME:-/home/beesy}/.config}/systemd/user"
STATE_DIR="${HERMES_HOME:-$DEFAULT_HERMES_HOME}/.state"
ESPERADO=stop
DRY_RUN=0
SMOKE_MODE=0
PROFILE=${RUNBOOK_PROFILE:-prod}

DROPIN_PATH=
STATE_FILE=
DROPINS_ANTES=
DROPINS_DEPOIS=
LOAD_STATE=
ACTIVE_STATE=
MAINPID_ANTES=0
MAINPID_DEPOIS=
NRESTARTS_ANTES=0
NRESTARTS_DEPOIS=
OOMPOLICY_ANTES=
OOMPOLICY_DEPOIS=
OOMPOLICY_EXPECTED=
DROPIN_CHANGED=0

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
Usage: oompolicy-continue-rollback.sh [--dry-run|--smoke] [flags]

Remove o drop-in do oompolicy-continue e aplica apenas com daemon-reload.

Flags:
  --unit NOME            unit do user manager (default: hermes-gateway)
  --dropin-dir DIR       diretorio de drop-ins do user manager
                         (default: ${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user)
  --state-dir DIR        estado de ida (default: $HERMES_HOME/.state,
                         HERMES_HOME default /home/beesy/.hermes)
  --esperado VALOR       OOMPolicy esperado depois da volta (default: stop;
                         aceita stop|continue|signal|kill)
  --card ID              id do card, so para carimbar o recibo
  --dry-run              imprime o plano sem mutar nada
  --smoke                somente leitura: revalida o esperado
EOF
}

need_value() {
  [ "$#" -ge 2 ] || abort "faltou valor para $1"
}

while [ "$#" -gt 0 ]; do
  opt=$1
  case $opt in
    --unit|--dropin-dir|--state-dir|--esperado|--card)
      need_value "$opt" "$@"
      val=$2
      case $opt in
        --unit) UNIT=$val ;;
        --dropin-dir) DROPIN_DIR=$val ;;
        --state-dir) STATE_DIR=$val ;;
        --esperado) ESPERADO=$val ;;
        --card) : ;;
      esac
      shift 2
      continue
      ;;
    --dry-run) DRY_RUN=1; shift; continue ;;
    --smoke) SMOKE_MODE=1; shift; continue ;;
    --apply|apply|--rollback) shift; continue ;;
    -h|--help) usage; exit 0 ;;
    *) abort "argumento desconhecido: $opt" ;;
  esac
done

[[ "$UNIT" =~ ^[A-Za-z0-9][A-Za-z0-9_.@-]{1,60}$ ]] || abort "unit invalida: $UNIT"
[[ "$ESPERADO" =~ ^(stop|continue|signal|kill)$ ]] || abort "esperado invalido: $ESPERADO"
case $PROFILE in
  lab|prod) ;;
  *) abort "profile invalido: $PROFILE" ;;
esac

DROPIN_PATH="$DROPIN_DIR/$UNIT.service.d/oompolicy.conf"
STATE_FILE="$STATE_DIR/oompolicy-continue.$PROFILE.json"

prop() { printf '%s\n' "$1" | sed -n "s/^$2=//p" | head -n1; }
show_unit() {
  systemctl --user show "$UNIT" \
    -p LoadState -p ActiveState -p MainPID -p NRestarts -p OOMPolicy \
    -p DropInPaths -p FragmentPath 2>/dev/null || true
}

realpath_py() {
  "$PY_INTERNAL" -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "$1"
}

check_profile_guard() {
  local dropin state
  dropin=$(realpath_py "$DROPIN_DIR") || abort "nao resolvi realpath de $DROPIN_DIR"
  state=$(realpath_py "$STATE_DIR") || abort "nao resolvi realpath de $STATE_DIR"
  case $PROFILE in
    lab)
      local p
      for p in "$dropin" "$state"; do
        case $p in
          "$FLEET_CONFIG"|"$FLEET_CONFIG"/*|"$FLEET_HOME"|"$FLEET_HOME"/*)
            abort "perfil lab recusa caminho vivo: $p"
            ;;
        esac
      done
      ;;
    prod)
      case $dropin in
        "$FLEET_CONFIG"/*) ;;
        *) abort "perfil prod exige --dropin-dir sob $FLEET_CONFIG, veio $dropin" ;;
      esac
      ;;
  esac
}

check_pending_reload() {
  local blocks line id='' offending=''
  blocks=$(systemctl --user show '*' -p Id -p NeedDaemonReload --no-pager 2>/dev/null || true)
  while IFS= read -r line; do
    case $line in
      Id=*) id=${line#Id=} ;;
      NeedDaemonReload=yes)
        case $id in
          ''|"$UNIT"|"$UNIT.service") ;;
          *) offending="$offending $id" ;;
        esac
        ;;
      '') id= ;;
    esac
  done <<<"$blocks"
  if [ -n "${offending# }" ]; then
    abort "recarga pendente de outra unit:${offending} — daemon-reload aplicaria a mudanca dela sem autorizacao"
  fi
}

read_before() {
  local out
  out=$(show_unit)
  LOAD_STATE=$(prop "$out" LoadState)
  ACTIVE_STATE=$(prop "$out" ActiveState)
  MAINPID_ANTES=$(prop "$out" MainPID)
  MAINPID_ANTES=${MAINPID_ANTES:-0}
  NRESTARTS_ANTES=$(prop "$out" NRestarts)
  NRESTARTS_ANTES=${NRESTARTS_ANTES:-0}
  OOMPOLICY_ANTES=$(prop "$out" OOMPolicy)
  DROPINS_ANTES=$(prop "$out" DropInPaths)
  log "antes: LoadState=${LOAD_STATE:-?} ActiveState=${ACTIVE_STATE:-?} MainPID=$MAINPID_ANTES NRestarts=$NRESTARTS_ANTES OOMPolicy=${OOMPOLICY_ANTES:-?}"
}

same_set() {
  local a b
  a=$(printf '%s\n' $1 | sed '/^$/d' | sort -u)
  b=$(printf '%s\n' $2 | sed '/^$/d' | sort -u)
  [ "$a" = "$b" ]
}

state_get() {
  [ -f "$STATE_FILE" ] || return 1
  "$PY_INTERNAL" -c 'import json,sys;d=json.load(open(sys.argv[1],encoding="utf-8"));v=d.get(sys.argv[2],"")
print("" if v is None else v)' "$STATE_FILE" "$1" 2>/dev/null
}

state_list() {
  [ -f "$STATE_FILE" ] || return 1
  "$PY_INTERNAL" -c 'import json,sys;d=json.load(open(sys.argv[1],encoding="utf-8"));print(" ".join(d.get(sys.argv[2]) or []))' \
    "$STATE_FILE" "$1" 2>/dev/null
}

remove_ours() {
  [ -f "$DROPIN_PATH" ] || { DROPIN_CHANGED=0; return 0; }
  if [ "$(head -n1 "$DROPIN_PATH")" != "$MARKER" ]; then
    abort "drop-in sem o marcador (de outra origem), nao removo: $DROPIN_PATH"
  fi
  rm -f "$DROPIN_PATH" || fail "nao removi $DROPIN_PATH"
  DROPIN_CHANGED=1
  log "drop-in removido: $DROPIN_PATH"
}

apply_reload() {
  if [ "$DROPIN_CHANGED" -eq 1 ]; then
    systemctl --user daemon-reload || fail "systemctl --user daemon-reload falhou"
    log "daemon-reload aplicado (1x)"
  else
    log "nada a recarregar: drop-in ja ausente"
  fi
}

run_proofs() {
  local out expected_mp expected_set
  out=$(systemctl --user show "$UNIT" -p OOMPolicy -p MainPID -p NRestarts -p ActiveState -p DropInPaths 2>/dev/null || true)
  log "$out"
  OOMPOLICY_DEPOIS=$(prop "$out" OOMPolicy)
  MAINPID_DEPOIS=$(prop "$out" MainPID)
  MAINPID_DEPOIS=${MAINPID_DEPOIS:-0}
  NRESTARTS_DEPOIS=$(prop "$out" NRestarts)
  NRESTARTS_DEPOIS=${NRESTARTS_DEPOIS:-0}
  ACTIVE_STATE=$(prop "$out" ActiveState)
  DROPINS_DEPOIS=$(prop "$out" DropInPaths)

  OOMPOLICY_EXPECTED=$(state_get oompolicy_antes)
  OOMPOLICY_EXPECTED=${OOMPOLICY_EXPECTED:-$ESPERADO}
  expected_mp=$(state_get mainpid_antes)
  expected_mp=${expected_mp:-$MAINPID_ANTES}

  [ "$OOMPOLICY_DEPOIS" = "$OOMPOLICY_EXPECTED" ] \
    || fail "OOMPolicy=${OOMPOLICY_DEPOIS:-<vazio>} (esperado $OOMPOLICY_EXPECTED)"
  [ "$MAINPID_DEPOIS" -gt 0 ] || fail "MainPID=${MAINPID_DEPOIS:-0} (esperado > 0)"
  [ "$MAINPID_DEPOIS" = "$expected_mp" ] || fail "MainPID mudou: $expected_mp -> $MAINPID_DEPOIS"
  [ "$NRESTARTS_DEPOIS" = "$NRESTARTS_ANTES" ] || fail "NRestarts mudou: $NRESTARTS_ANTES -> $NRESTARTS_DEPOIS"
  [ "$ACTIVE_STATE" = active ] || fail "ActiveState=${ACTIVE_STATE:-<vazio>} (esperado active)"

  expected_set=
  if [ -f "$STATE_FILE" ]; then
    expected_set=$(state_list dropin_paths_antes)
  fi
  if [ -z "$expected_set" ]; then
    local kept='' p
    for p in $DROPINS_ANTES; do
      [ "$p" = "$DROPIN_PATH" ] || kept="$kept $p"
    done
    expected_set=${kept# }
  fi
  same_set "$expected_set" "$DROPINS_DEPOIS" \
    || fail "DropInPaths=$DROPINS_DEPOIS nao voltou ao conjunto de antes ($expected_set)"
}

emit_json() {
  local verdict=$1 dry=$2
  RUNBOOK_VERDICT="$verdict" RUNBOOK_DRY="$dry" RUNBOOK_UNIT="$UNIT" \
  RUNBOOK_MP="$MAINPID_DEPOIS" RUNBOOK_MPA="$MAINPID_ANTES" \
  RUNBOOK_NR="$NRESTARTS_DEPOIS" RUNBOOK_NRA="$NRESTARTS_ANTES" \
  RUNBOOK_DROPIN="$DROPIN_PATH" \
  "$PY_INTERNAL" - <<'PY'
import json
import os

mp = os.environ.get("RUNBOOK_MP") or os.environ.get("RUNBOOK_MPA") or "0"
nr = os.environ.get("RUNBOOK_NR") or os.environ.get("RUNBOOK_NRA") or "0"
data = {
    "runbook": "oompolicy-continue-rollback",
    "verdict": os.environ["RUNBOOK_VERDICT"],
    "unit": os.environ["RUNBOOK_UNIT"],
    "oompolicy": os.environ.get("RUNBOOK_OOM") or "stop",
    "mainpid": int(mp),
    "nrestarts": int(nr),
    "dropin": os.environ["RUNBOOK_DROPIN"],
    "dry_run": os.environ.get("RUNBOOK_DRY") == "1",
}
print(json.dumps(data, ensure_ascii=False))
PY
}

rollback_noop() {
  printf 'ROLLBACK JA APLICADO\n'
  RUNBOOK_OOM="$ESPERADO" emit_json ok 0
  exit 0
}

do_dry_run() {
  local how
  check_profile_guard
  if [ ! -f "$STATE_FILE" ] && [ ! -f "$DROPIN_PATH" ]; then
    printf 'plano: nada aplicado (sem estado, sem drop-in); ROLLBACK JA APLICADO seria impresso\n'
    log "DRY-RUN: nada foi mutado"
    RUNBOOK_OOM="$ESPERADO" emit_json ok 1
    exit 0
  fi
  read_before
  printf 'plano: unit=%s\n' "$UNIT"
  printf 'plano: dropin=%s\n' "$DROPIN_PATH"
  how="remover o drop-in e systemctl --user daemon-reload (1x)"
  [ -f "$DROPIN_PATH" ] || how="drop-in ja ausente; sem daemon-reload"
  printf 'plano: %s\n' "$how"
  printf 'plano: provas: OOMPolicy=%s, MainPID inalterado, NRestarts inalterado, ActiveState=active, DropInPaths=antes\n' \
    "$ESPERADO"
  printf 'plano: a unit nao e reiniciada\n'
  log "DRY-RUN: nada foi mutado"
  RUNBOOK_OOM="$ESPERADO" emit_json ok 1
  exit 0
}

do_smoke() {
  local out expected
  check_profile_guard
  out=$(systemctl --user show "$UNIT" -p OOMPolicy -p ActiveState -p DropInPaths 2>/dev/null || true)
  [ "$(prop "$out" ActiveState)" = active ] || smoke_fail "ActiveState=$(prop "$out" ActiveState) (esperado active)"
  expected=$(state_get oompolicy_antes)
  expected=${expected:-$ESPERADO}
  [ "$(prop "$out" OOMPolicy)" = "$expected" ] || smoke_fail "OOMPolicy=$(prop "$out" OOMPolicy) (esperado $expected)"
  case " $(prop "$out" DropInPaths) " in
    *" $DROPIN_PATH "*) smoke_fail "drop-in $DROPIN_PATH ainda presente em DropInPaths" ;;
  esac
  printf 'SMOKE OK\n'
}

smoke_fail() { printf 'SMOKE FAIL: %s\n' "$1" >&2; exit 3; }

do_apply() {
  check_profile_guard
  if [ ! -f "$STATE_FILE" ] && [ ! -f "$DROPIN_PATH" ]; then
    rollback_noop
  fi
  read_before
  [ "$LOAD_STATE" = loaded ] || abort "unit $UNIT nao esta carregada (LoadState=${LOAD_STATE:-<vazio>})"
  [ "$ACTIVE_STATE" = active ] || abort "unit $UNIT nao esta rodando (ActiveState=${ACTIVE_STATE:-<vazio>}); nao se mexe numa unit parada"
  check_pending_reload
  remove_ours
  apply_reload
  run_proofs
  local ts
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  if [ -f "$STATE_FILE" ]; then
    mv -f "$STATE_FILE" "${STATE_FILE%.json}.rolled-back.$ts.json" \
      || fail "nao renomeei $STATE_FILE"
  fi
  log "ROLLBACK OK: OOMPolicy -> $OOMPOLICY_DEPOIS; MainPID=$MAINPID_DEPOIS NRestarts=$NRESTARTS_DEPOIS"
  RUNBOOK_OOM="$OOMPOLICY_DEPOIS" emit_json ok 0
}

if [ "$SMOKE_MODE" -eq 1 ]; then
  do_smoke
  exit 0
fi

if [ "$DRY_RUN" -eq 1 ]; then
  do_dry_run
fi

do_apply
