#!/usr/bin/env bash
# Troca OOMPolicy da unit de usuario do gateway para `continue` por um drop-in novo
# e aplica com `systemctl --user daemon-reload`. O processo da unit continua o mesmo
# (MainPID e NRestarts inalterados): a morte de um filho por OOM deixa de derrubar o
# gateway inteiro. A unit nao e reiniciada: o ponto e ela seguir de pe.
#
# Contrato do executor: /bin/bash oompolicy-continue.sh <flags>
#   (sem --dry-run e sem --smoke)  aplica o drop-in + daemon-reload + provas + estado
#   --dry-run                      imprime o plano (plano: ...) sem mutar nada
#   --smoke                        somente leitura: revalida o estado e as provas
#
# Exit: 0 ok, 2 precondicao/abort, 3 falha operacional (o executor dispara o rollback).
set -uo pipefail

DEFAULT_UNIT=hermes-gateway
DEFAULT_HERMES_HOME=/home/beesy/.hermes
FLEET_CONFIG=/home/beesy/.config
FLEET_HOME=/home/beesy/.hermes
MARKER='# gerenciado por ops/runbooks/oompolicy-continue.sh — nao edite a mao'

UNIT=$DEFAULT_UNIT
DROPIN_DIR="${XDG_CONFIG_HOME:-${HOME:-/home/beesy}/.config}/systemd/user"
STATE_DIR="${HERMES_HOME:-$DEFAULT_HERMES_HOME}/.state"
CARD=
DRY_RUN=0
SMOKE_MODE=0
PROFILE=${RUNBOOK_PROFILE:-prod}

DROPIN_PATH=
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
FRAGMENT_PATH=
DROPIN_CHANGED=0
SCRIPT_SHA=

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
Usage: oompolicy-continue.sh [--dry-run|--smoke] [flags]

Troca OOMPolicy para continue por drop-in novo, aplicado apenas com daemon-reload.

Flags:
  --unit NOME            unit do user manager (default: hermes-gateway)
  --dropin-dir DIR       diretorio de drop-ins do user manager
                         (default: ${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user)
  --state-dir DIR        estado e recibo (default: $HERMES_HOME/.state,
                         HERMES_HOME default /home/beesy/.hermes)
  --card ID              id do card, so para carimbar o estado
  --dry-run              imprime o plano sem mutar nada
  --smoke                somente leitura: revalida o estado e as provas
EOF
}

dropin_content() {
  cat <<'EOF'
# gerenciado por ops/runbooks/oompolicy-continue.sh — nao edite a mao
[Service]
OOMPolicy=continue
EOF
}

need_value() {
  [ "$#" -ge 2 ] || abort "faltou valor para $1"
}

while [ "$#" -gt 0 ]; do
  opt=$1
  case $opt in
    --unit|--dropin-dir|--state-dir|--card)
      need_value "$opt" "$@"
      val=$2
      case $opt in
        --unit) UNIT=$val ;;
        --dropin-dir) DROPIN_DIR=$val ;;
        --state-dir) STATE_DIR=$val ;;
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
case $PROFILE in
  lab|prod) ;;
  *) abort "profile invalido: $PROFILE" ;;
esac

DROPIN_PATH="$DROPIN_DIR/$UNIT.service.d/oompolicy.conf"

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
  FRAGMENT_PATH=$(prop "$out" FragmentPath)
  log "antes: LoadState=${LOAD_STATE:-?} ActiveState=${ACTIVE_STATE:-?} MainPID=$MAINPID_ANTES NRestarts=$NRESTARTS_ANTES OOMPolicy=${OOMPOLICY_ANTES:-?} FragmentPath=${FRAGMENT_PATH:-?}"
}

preflight() {
  check_profile_guard
  read_before
  [ "$LOAD_STATE" = loaded ] || abort "unit $UNIT nao esta carregada (LoadState=${LOAD_STATE:-<vazio>})"
  [ "$ACTIVE_STATE" = active ] || abort "unit $UNIT nao esta rodando (ActiveState=${ACTIVE_STATE:-<vazio>}); nao se mexe numa unit parada"
  check_pending_reload
}

# Conjunto de caminhos separados por espaco; igualdade sem ordem nem repeticao.
same_set() {
  local a b
  a=$(printf '%s\n' $1 | sed '/^$/d' | sort -u)
  b=$(printf '%s\n' $2 | sed '/^$/d' | sort -u)
  [ "$a" = "$b" ]
}

write_state() {
  local depois=$1 afile
  mkdir -p "$STATE_DIR" || fail "nao criei $STATE_DIR"
  afile="$STATE_DIR/oompolicy-continue.$PROFILE.json"
  RUNBOOK_STATE_TARGET="$afile" \
  RUNBOOK_SHA="$SCRIPT_SHA" RUNBOOK_UNIT="$UNIT" RUNBOOK_DROPIN="$DROPIN_PATH" \
  RUNBOOK_DROPINS_ANTES="$DROPINS_ANTES" RUNBOOK_OOM_ANTES="$OOMPOLICY_ANTES" \
  RUNBOOK_OOM_DEPOIS="$depois" RUNBOOK_MPA="$MAINPID_ANTES" RUNBOOK_MPD="$MAINPID_DEPOIS" \
  RUNBOOK_NRA="$NRESTARTS_ANTES" RUNBOOK_NRD="$NRESTARTS_DEPOIS" \
  RUNBOOK_CARD="$CARD" RUNBOOK_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  "$PY_INTERNAL" - "$afile.tmp.$$" <<'PY'
import json
import os
import sys


def num(name):
    raw = os.environ.get(name, "")
    return int(raw) if raw not in ("", "None") else None


data = {
    "script_sha256": os.environ["RUNBOOK_SHA"],
    "unit": os.environ["RUNBOOK_UNIT"],
    "dropin_path": os.environ["RUNBOOK_DROPIN"],
    "dropin_paths_antes": (os.environ.get("RUNBOOK_DROPINS_ANTES") or "").split(),
    "oompolicy_antes": os.environ.get("RUNBOOK_OOM_ANTES") or None,
    "oompolicy_depois": os.environ.get("RUNBOOK_OOM_DEPOIS") or None,
    "mainpid_antes": num("RUNBOOK_MPA"),
    "mainpid_depois": num("RUNBOOK_MPD"),
    "nrestarts_antes": num("RUNBOOK_NRA"),
    "nrestarts_depois": num("RUNBOOK_NRD"),
    "card": os.environ.get("RUNBOOK_CARD") or "",
    "applied_at": os.environ["RUNBOOK_AT"],
}
tmp = sys.argv[1]
with open(tmp, "w", encoding="utf-8") as fh:
    json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
    fh.write("\n")
os.replace(tmp, os.environ["RUNBOOK_STATE_TARGET"])
PY
}

dropin_identical() {
  [ -f "$DROPIN_PATH" ] || return 1
  cmp -s <(dropin_content) "$DROPIN_PATH"
}

ensure_dropin() {
  local dir="$DROPIN_DIR/$UNIT.service.d"
  if [ -f "$DROPIN_PATH" ]; then
    if [ "$(head -n1 "$DROPIN_PATH")" != "$MARKER" ]; then
      abort "drop-in existente sem o marcador (de outra origem): $DROPIN_PATH"
    fi
    if dropin_identical; then
      log "ja aplicado: drop-in identico em $DROPIN_PATH"
      DROPIN_CHANGED=0
      return 0
    fi
  fi
  mkdir -p "$dir" || fail "nao criei $dir"
  dropin_content >"$DROPIN_PATH" || fail "nao escrevi $DROPIN_PATH"
  DROPIN_CHANGED=1
  log "drop-in escrito: $DROPIN_PATH"
}

apply_reload() {
  if [ "$DROPIN_CHANGED" -eq 1 ]; then
    systemctl --user daemon-reload || fail "systemctl --user daemon-reload falhou"
    log "daemon-reload aplicado (1x)"
  else
    log "ja aplicado: drop-in nao mudou; daemon-reload nao repetido"
  fi
}

run_proofs() {
  local out
  out=$(systemctl --user show "$UNIT" -p OOMPolicy -p MainPID -p NRestarts -p ActiveState -p DropInPaths 2>/dev/null || true)
  log "$out"
  OOMPOLICY_DEPOIS=$(prop "$out" OOMPolicy)
  MAINPID_DEPOIS=$(prop "$out" MainPID)
  MAINPID_DEPOIS=${MAINPID_DEPOIS:-0}
  NRESTARTS_DEPOIS=$(prop "$out" NRestarts)
  NRESTARTS_DEPOIS=${NRESTARTS_DEPOIS:-0}
  ACTIVE_STATE=$(prop "$out" ActiveState)
  DROPINS_DEPOIS=$(prop "$out" DropInPaths)

  [ "$OOMPOLICY_DEPOIS" = continue ] || fail "OOMPolicy=${OOMPOLICY_DEPOIS:-<vazio>} (esperado continue)"
  [ "$MAINPID_DEPOIS" -gt 0 ] || fail "MainPID=${MAINPID_DEPOIS:-0} (esperado > 0)"
  [ "$MAINPID_DEPOIS" = "$MAINPID_ANTES" ] || fail "MainPID mudou: $MAINPID_ANTES -> $MAINPID_DEPOIS"
  [ "$NRESTARTS_DEPOIS" = "$NRESTARTS_ANTES" ] || fail "NRestarts mudou: $NRESTARTS_ANTES -> $NRESTARTS_DEPOIS"
  [ "$ACTIVE_STATE" = active ] || fail "ActiveState=${ACTIVE_STATE:-<vazio>} (esperado active)"
  same_set "$DROPINS_ANTES $DROPIN_PATH" "$DROPINS_DEPOIS" \
    || fail "DropInPaths=$DROPINS_DEPOIS nao e antes + nosso drop-in"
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
    "runbook": "oompolicy-continue",
    "verdict": os.environ["RUNBOOK_VERDICT"],
    "unit": os.environ["RUNBOOK_UNIT"],
    "oompolicy": "continue",
    "mainpid": int(mp),
    "nrestarts": int(nr),
    "dropin": os.environ["RUNBOOK_DROPIN"],
    "dry_run": os.environ.get("RUNBOOK_DRY") == "1",
}
print(json.dumps(data, ensure_ascii=False))
PY
}

state_get() {
  [ -f "$STATE_FILE" ] || return 1
  "$PY_INTERNAL" -c 'import json,sys;d=json.load(open(sys.argv[1],encoding="utf-8"));v=d.get(sys.argv[2],"")
print("" if v is None else v)' "$STATE_FILE" "$1" 2>/dev/null
}

smoke_fail() { printf 'SMOKE FAIL: %s\n' "$1" >&2; exit 3; }

do_smoke() {
  local out want_mp want_sha
  STATE_FILE="$STATE_DIR/oompolicy-continue.$PROFILE.json"
  [ -f "$STATE_FILE" ] || smoke_fail "estado ausente: $STATE_FILE"
  want_sha=$(state_get script_sha256)
  [ -n "$want_sha" ] || smoke_fail "estado sem script_sha256: $STATE_FILE"
  [ "$want_sha" = "$SCRIPT_SHA" ] || smoke_fail "script_sha256 do estado ($want_sha) difere do script atual ($SCRIPT_SHA)"
  out=$(systemctl --user show "$UNIT" -p OOMPolicy -p MainPID -p ActiveState -p DropInPaths 2>/dev/null || true)
  [ "$(prop "$out" OOMPolicy)" = continue ] || smoke_fail "OOMPolicy=$(prop "$out" OOMPolicy) (esperado continue)"
  [ "$(prop "$out" ActiveState)" = active ] || smoke_fail "ActiveState=$(prop "$out" ActiveState) (esperado active)"
  want_mp=$(state_get mainpid_depois)
  [ -n "$want_mp" ] || smoke_fail "estado sem mainpid_depois: $STATE_FILE"
  [ "$(prop "$out" MainPID)" = "$want_mp" ] || smoke_fail "MainPID=$(prop "$out" MainPID) != mainpid_depois=$want_mp"
  case " $(prop "$out" DropInPaths) " in
    *" $DROPIN_PATH "*) ;;
    *) smoke_fail "drop-in $DROPIN_PATH ausente de DropInPaths" ;;
  esac
  printf 'SMOKE OK\n'
}

do_dry_run() {
  preflight
  printf 'plano: unit=%s\n' "$UNIT"
  printf 'plano: dropin=%s\n' "$DROPIN_PATH"
  printf 'plano: conteudo do drop-in:\n'
  dropin_content | sed 's/^/plano:   /'
  if dropin_identical; then
    printf 'plano: drop-in identico ja existe; daemon-reload nao seria chamado\n'
  else
    printf 'plano: escrever o drop-in acima\n'
    printf 'plano: systemctl --user daemon-reload (1x)\n'
  fi
  printf 'plano: provas: OOMPolicy=continue, MainPID=%s inalterado, NRestarts=%s inalterado, ActiveState=active, DropInPaths=antes+dropin\n' \
    "$MAINPID_ANTES" "$NRESTARTS_ANTES"
  printf 'plano: a unit nao e reiniciada; so daemon-reload\n'
  log "DRY-RUN: nada foi mutado"
  emit_json ok 1
  exit 0
}

do_apply() {
  preflight
  SCRIPT_SHA=$("$PY_INTERNAL" -c 'import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$0") \
    || fail "nao calculei o sha256 de $0"
  ensure_dropin
  write_state ""
  apply_reload
  run_proofs
  write_state "$OOMPOLICY_DEPOIS"
  log "APLICADO: OOMPolicy ${OOMPOLICY_ANTES:-?} -> $OOMPOLICY_DEPOIS; MainPID=$MAINPID_DEPOIS NRestarts=$NRESTARTS_DEPOIS"
  emit_json ok 0
}

# O sha e necessario no smoke; calculado ali para nao depender de apply.
if [ "$SMOKE_MODE" -eq 1 ]; then
  SCRIPT_SHA=$("$PY_INTERNAL" -c 'import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$0") \
    || smoke_fail "nao calculei o sha256 de $0"
  do_smoke
  exit 0
fi

if [ "$DRY_RUN" -eq 1 ]; then
  do_dry_run
fi

do_apply
