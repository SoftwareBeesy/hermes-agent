#!/usr/bin/env bash
# Troca a origem do updater do Hermes para o fork SoftwareBeesy/hermes-agent.
# O ref de instalacao e release/v0.23.5.1 (linha congelada por tag); a main e
# linha de integracao e nao e fonte de instalacao.
#
# Contrato do executor: /bin/bash troca-origem.sh <flags>
#   --apply                      executa a troca (pausa a frota antes de mutar git)
#   --smoke                      valida o resultado (fase pausada ou pos-resume)
#   --resume                     retoma a frota e roda o smoke pos-resume
#   --rollback                   delega ao troca-origem-rollback.sh
#   --dry-run                    pre-visualiza o verbo (precondicoes + plano), sem
#                                mutar nada; sozinho equivale a --apply --dry-run
#
# Exit: 0 ok, 2 precondicao/abort, 3 falha operacional.
# Fala somente bash builtins + python3 + coreutils (git e permitido).
set -uo pipefail

DEFAULT_INSTALL_DIR=/home/beesy/.hermes/hermes-agent
DEFAULT_HERMES_HOME=/home/beesy/.hermes
DEFAULT_FLEET_HOME=/home/beesy/.hermes
DEFAULT_FORK_URL=https://github.com/SoftwareBeesy/hermes-agent.git
MIN_DISK_KIB=8388608
UPDATE_TIMEOUT=1500

MODE=
DRY_RUN=0
INSTALL_DIR=$DEFAULT_INSTALL_DIR
INSTALL_DIR_SET=0
HERMES_HOME_DIR=$DEFAULT_HERMES_HOME
HERMES_HOME_SET=0
HERMES_BIN=
HERMES_BIN_SET=0
STATE_DIR=$PWD/.state
STATE_DIR_SET=0
PROFILE=${RUNBOOK_PROFILE:-lab}
PIN=
FORK_URL=$DEFAULT_FORK_URL
BRANCH="release/v0.23.5.1"   # ref de instalação da frota (refs/heads/release/v0.23.5.1; linha congelada por tag; main é linha de integração)

log() { printf '%s\n' "$*"; }
abort() { printf 'ABORT: %s\n' "$*" >&2; exit 2; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 3; }

usage() {
  cat <<'EOF'
Usage: troca-origem.sh <--apply|--smoke|--resume|--rollback> [--dry-run] [flags]

Flags comuns:
  --install-dir DIR    clone git do Hermes (default: /home/beesy/.hermes/hermes-agent)
  --hermes-home DIR    HERMES_HOME da frota (default: /home/beesy/.hermes)
  --hermes-bin PATH    binario do hermes (default: <install>/.hermes/bin/hermes, senao PATH)
  --state-dir DIR      diretorio de estado (default: $PWD/.state)
  --profile lab|prod   perfil da frota (default: $RUNBOOK_PROFILE ou lab)
  --fork-url URL       origem do fork (default: https://github.com/SoftwareBeesy/hermes-agent.git)
  --branch NOME        ref de instalação no fork (default: release/v0.23.5.1)
  --pin SHA            commit pinado do fork (obrigatorio em --apply)
  --dry-run            pre-visualiza o verbo (precondicoes + plano), sem mutar nada;
                       sozinho equivale a --apply --dry-run
EOF
}

need_value() {
  [ "$#" -ge 2 ] || abort "faltou valor para $1"
}

valid_branch() {
  local ref=$1
  [[ "$ref" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]{0,100}$ ]] || return 1
  case $ref in
    *..*) return 1 ;;
    */) return 1 ;;
    -|--) return 1 ;;
  esac
  return 0
}

sha256_file() {
  python3 - "$1" <<'PY'
import hashlib
import sys
h = hashlib.sha256()
with open(sys.argv[1], "rb") as fh:
    for chunk in iter(lambda: fh.read(65536), b""):
        h.update(chunk)
print(h.hexdigest())
PY
}

resolve_path() {
  python3 - "$1" <<'PY'
import os
import sys
print(os.path.realpath(os.path.expanduser(sys.argv[1])))
PY
}

state_file() {
  printf '%s/troca-origem.%s.json' "$STATE_DIR" "$PROFILE"
}

state_get() {
  local file=$1 key=$2
  python3 - "$file" "$key" <<'PY'
import json
import sys
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        data = json.load(fh)
except Exception:
    sys.exit(0)
if not isinstance(data, dict):
    sys.exit(0)
value = data.get(sys.argv[2])
if value is None:
    sys.exit(0)
if isinstance(value, bool):
    print("true" if value else "false")
else:
    print(value)
PY
}

state_set() {
  local file=$1
  shift
  python3 - "$file" "$@" <<'PY'
import json
import os
import sys
path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        data = {}
except Exception:
    data = {}
it = iter(sys.argv[2:])
for key, value in zip(it, it):
    if value.lower() in ("true", "false"):
        data[key] = value.lower() == "true"
    else:
        data[key] = value
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as fh:
    json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
    fh.write("\n")
os.replace(tmp, path)
PY
}

run_hermes() {
  HERMES_HOME="$HERMES_HOME_DIR" "$HERMES_BIN" "$@"
}

cleanup_smoke() {
  [ -n "${STATE_DIR:-}" ] || return 0
  rm -rf "$STATE_DIR/kanban-smoke" "$STATE_DIR/hooks-smoke" 2>/dev/null || true
}

delegate_rollback() {
  local dir sibling
  dir=$(dirname "$0")
  sibling=$dir/troca-origem-rollback.sh
  [ -f "$sibling" ] || sibling=$PWD/ops/runbooks/troca-origem-rollback.sh
  [ -f "$sibling" ] || abort "script de rollback nao encontrado"
  exec /bin/bash "$sibling" "$@"
}

for _arg in "$@"; do
  [ "$_arg" = "--rollback" ] && delegate_rollback "$@"
done

while [ "$#" -gt 0 ]; do
  opt=$1
  case $opt in
    --apply) MODE=apply; shift; continue ;;
    --smoke) MODE=smoke; shift; continue ;;
    --resume) MODE=resume; shift; continue ;;
    --dry-run) DRY_RUN=1; shift; continue ;;
    --branch)
      need_value "$opt" "$@"
      valid_branch "$2" \
        || abort "--branch invalido: $2 (esperado ref de branch, ex.: release/v0.23.5.1)"
      BRANCH=$2
      shift 2
      continue
      ;;
    --install-dir|--hermes-home|--hermes-bin|--state-dir|--profile|--fork-url|--pin)
      need_value "$opt" "$@"
      val=$2
      case $opt in
        --install-dir) INSTALL_DIR=$val; INSTALL_DIR_SET=1 ;;
        --hermes-home) HERMES_HOME_DIR=$val; HERMES_HOME_SET=1 ;;
        --hermes-bin) HERMES_BIN=$val; HERMES_BIN_SET=1 ;;
        --state-dir) STATE_DIR=$val; STATE_DIR_SET=1 ;;
        --profile) PROFILE=$val ;;
        --fork-url) FORK_URL=$val ;;
        --pin) PIN=$val ;;
      esac
      shift 2
      continue
      ;;
    -h|--help) usage; exit 0 ;;
    *) abort "argumento desconhecido: $opt" ;;
  esac
done

# --dry-run sozinho e o modo seco do --apply; com um verbo explicito, pre-visualiza
# aquele verbo (mesmo formato de plano, sem mutar).
if [ -z "$MODE" ] && [ "$DRY_RUN" -eq 1 ]; then
  MODE=apply
fi
[ -n "$MODE" ] || { usage >&2; abort "informe um verbo (--apply, --smoke, --resume, --rollback); --dry-run sozinho pre-visualiza --apply"; }
[[ "$PROFILE" =~ ^[A-Za-z0-9_-]+$ ]] || abort "profile invalido: $PROFILE"

load_state_paths() {
  local sf
  sf=$(state_file)
  [ -f "$sf" ] || abort "estado ausente: $sf (rode --apply primeiro)"
  if [ "$INSTALL_DIR_SET" -eq 0 ]; then
    INSTALL_DIR=$(state_get "$sf" install_dir)
    [ -n "$INSTALL_DIR" ] || abort "estado sem install_dir"
  fi
  if [ "$HERMES_HOME_SET" -eq 0 ]; then
    HERMES_HOME_DIR=$(state_get "$sf" hermes_home)
    [ -n "$HERMES_HOME_DIR" ] || abort "estado sem hermes_home"
  fi
}

resolve_hermes_bin() {
  if [ "$HERMES_BIN_SET" -eq 0 ]; then
    if [ -x "$INSTALL_DIR/.hermes/bin/hermes" ]; then
      HERMES_BIN=$INSTALL_DIR/.hermes/bin/hermes
    else
      HERMES_BIN=$(command -v hermes 2>/dev/null || true)
    fi
  fi
  [ -n "$HERMES_BIN" ] && [ -x "$HERMES_BIN" ] || abort "hermes nao encontrado (use --hermes-bin)"
}

check_disk() {
  local line fs blocks used avail rest
  line=$(df -Pk "$1" 2>/dev/null | tail -n 1) || abort "df falhou em $1"
  read -r fs blocks used avail rest <<<"$line"
  case $avail in
    ''|*[!0-9]*) abort "saida inesperada do df: $line" ;;
  esac
  [ "$avail" -ge "$MIN_DISK_KIB" ] \
    || abort "disco insuficiente em $1: ${avail} KiB livres < 8 GiB"
}

check_profile_guard() {
  local fleet home
  fleet=$(resolve_path "$DEFAULT_FLEET_HOME")
  home=$(resolve_path "$HERMES_HOME_DIR")
  case $PROFILE in
    lab)
      [ "$home" != "$fleet" ] || abort "profile lab nao pode usar o home da frota ($fleet)"
      ;;
    prod)
      [ "$home" = "$fleet" ] || abort "profile prod exige o home da frota ($fleet), veio $home"
      ;;
    *) abort "profile invalido: $PROFILE" ;;
  esac
}

preconditions_apply() {
  [[ "$PIN" =~ ^[0-9a-f]{40}$ ]] || abort "--pin deve ser um sha de 40 hex (veio: ${PIN:-<vazio>})"
  [ -e "$INSTALL_DIR/.git" ] || abort "install-dir nao e um clone git: $INSTALL_DIR"
  git -C "$INSTALL_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
    || abort "install-dir nao e worktree git: $INSTALL_DIR"
  [ -z "$(git -C "$INSTALL_DIR" status --porcelain 2>/dev/null)" ] \
    || abort "worktree sujo em $INSTALL_DIR (limpe antes)"
  check_profile_guard
  [ -d "$HERMES_HOME_DIR" ] || abort "hermes-home nao existe: $HERMES_HOME_DIR"
  [ -f "$HERMES_HOME_DIR/config.yaml" ] || abort "hermes-home sem config.yaml: $HERMES_HOME_DIR"
  check_disk "$INSTALL_DIR"
  local out rc remote
  out=$(HERMES_HOME="$HERMES_HOME_DIR" "$HERMES_BIN" --version 2>&1)
  rc=$?
  [ "$rc" -eq 0 ] || abort "hermes --version falhou (rc=$rc): $out"
  remote=$(git ls-remote "$FORK_URL" "refs/heads/$BRANCH" 2>/dev/null) \
    || abort "git ls-remote falhou para $FORK_URL"
  remote=${remote%%[[:space:]]*}
  [ -n "$remote" ] || abort "fork sem refs/heads/$BRANCH: $FORK_URL"
  [ "$remote" = "$PIN" ] \
    || abort "pin divergente: fork $BRANCH=$remote, --pin=$PIN"
}

print_plan() {
  log "PLANO DE TROCA DE ORIGEM"
  log "  install-dir:   $INSTALL_DIR"
  log "  hermes-home:   $HERMES_HOME_DIR"
  log "  hermes-bin:    $HERMES_BIN"
  log "  profile:       $PROFILE"
  log "  estado:        $(state_file)"
  log "  fork:          $FORK_URL"
  log "  branch:        $BRANCH"
  log "  pin:           $PIN"
  log "  1. git remote set-url origin $FORK_URL"
  log "  2. hermes update --yes --branch $BRANCH (timeout ${UPDATE_TIMEOUT}s)"
  log "  3. verifica --version, git log -1, git status --porcelain, HEAD == pin"
  log "  4. grava estado applied e mantem a frota pausada (sem hermes resume aqui)"
}

do_apply() {
  resolve_hermes_bin
  preconditions_apply

  # O --apply sai antes dos gates de estado, entao imprime o plano mesmo com estado
  # legado; o --smoke confere script_sha256 ANTES (fail-closed, escolha nao acidente).
  if [ "$DRY_RUN" -eq 1 ]; then
    print_plan
    log "DRY-RUN: nada foi mutado"
    exit 0
  fi

  local sf prev_origin cur_origin cur_head out rc
  sf=$(state_file)
  mkdir -p "$STATE_DIR" || fail "nao criei $STATE_DIR"

  if [ -f "$sf" ]; then
    local phase st_pin st_sha self_sha
    phase=$(state_get "$sf" phase)
    st_pin=$(state_get "$sf" pin)
    st_sha=$(state_get "$sf" script_sha256)
    self_sha=$(sha256_file "$0")
    cur_origin=$(git -C "$INSTALL_DIR" remote get-url origin 2>/dev/null || true)
    cur_head=$(git -C "$INSTALL_DIR" rev-parse HEAD 2>/dev/null || true)
    if [ "$phase" = "applied" ] && [ "$st_pin" = "$PIN" ] \
       && [ "$cur_origin" = "$FORK_URL" ] && [ "$cur_head" = "$PIN" ]; then
      # Gate de integridade do estado: nao reporta idempotencia sem saber QUAL script
      # gravou o estado. Estado sem script_sha256 (artesanal/legado) tem procedencia
      # desconhecida — falha fechado em vez de afirmar "APPLY OK" sem comparacao.
      if [ -z "$st_sha" ]; then
        abort "estado sem script_sha256 em $sf (procedencia desconhecida); a frota nao foi re-pausada neste abort; grave script_sha256=$(sha256_file "$0") no estado ou apague o arquivo para refazer o apply do zero"
      fi
      if [ "$st_sha" != "$self_sha" ]; then
        abort "sha do script diverge do estado (script editado apos o apply); rode --smoke ou reavalie"
      fi
      out=$(run_hermes pause 2>&1) || fail "hermes pause falhou: $out"
      [ -f "$HERMES_HOME_DIR/ESTOP" ] || fail "pause nao criou $HERMES_HOME_DIR/ESTOP"
      log "APPLY OK head=$cur_head pin=$PIN (idempotente, update nao executado)"
      log "FROTA PAUSADA — retome com: /bin/bash ops/runbooks/troca-origem.sh --resume"
      exit 0
    fi
  fi

  out=$(run_hermes pause 2>&1) || fail "hermes pause falhou: $out"
  [ -f "$HERMES_HOME_DIR/ESTOP" ] || fail "pause nao criou $HERMES_HOME_DIR/ESTOP"

  prev_origin=$(git -C "$INSTALL_DIR" remote get-url origin 2>/dev/null || true)
  if [ -n "$prev_origin" ]; then
    git -C "$INSTALL_DIR" remote set-url origin "$FORK_URL" \
      || fail "git remote set-url falhou"
  else
    git -C "$INSTALL_DIR" remote add origin "$FORK_URL" \
      || fail "git remote add origin falhou"
  fi
  local head_before
  head_before=$(git -C "$INSTALL_DIR" rev-parse HEAD 2>/dev/null || true)

  state_set "$sf" phase updating profile "$PROFILE" install_dir "$INSTALL_DIR" \
    hermes_home "$HERMES_HOME_DIR" previous_origin "$prev_origin" \
    fork_url "$FORK_URL" branch "$BRANCH" pin "$PIN" head_before "$head_before" paused true

  out=$(timeout "$UPDATE_TIMEOUT" env HERMES_HOME="$HERMES_HOME_DIR" \
    "$HERMES_BIN" update --yes --branch "$BRANCH" 2>&1)
  rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '%s\n' "$out" >&2
    state_set "$sf" phase update-failed
    fail "hermes update falhou (rc=$rc); frota segue pausada, rode --rollback"
  fi

  local head_after
  head_after=$(git -C "$INSTALL_DIR" rev-parse HEAD 2>/dev/null || true)
  run_hermes --version >/dev/null 2>&1 || fail "hermes --version falhou apos update"
  git -C "$INSTALL_DIR" log -1 >/dev/null 2>&1 || fail "git log -1 falhou apos update"
  [ -z "$(git -C "$INSTALL_DIR" status --porcelain 2>/dev/null)" ] \
    || fail "worktree sujo apos update"
  [ "$head_after" = "$PIN" ] || fail "HEAD ($head_after) != pin ($PIN)"

  state_set "$sf" phase applied head_after "$head_after" paused true \
    branch "$BRANCH" applied_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    script_sha256 "${RUNBOOK_SHA256:-$(sha256_file "$0")}"
  log "APPLY OK head=$head_after pin=$PIN"
  log "FROTA PAUSADA — retome com: troca-origem.sh --resume --profile $PROFILE"
}

smoke_paths() {
  SMOKE_KANBAN=$STATE_DIR/kanban-smoke
  SMOKE_HOOKS=$STATE_DIR/hooks-smoke
  mkdir -p "$SMOKE_KANBAN" "$SMOKE_HOOKS" || fail "SMOKE FAIL estado (nao criei dirs do smoke)"
}

kanban_smoke() {
  smoke_cli HERMES_HOME="$HERMES_HOME_DIR" HERMES_KANBAN_HOME="$SMOKE_KANBAN" \
    "$HERMES_BIN" kanban --board smoke "$@"
}

hooks_smoke() {
  smoke_cli HERMES_HOME="$SMOKE_HOOKS" "$HERMES_BIN" hooks test "$@"
}

# O ambiente herdado de um worker/agente pina o dispatcher no board de producao
# (HERMES_KANBAN_DB) e marca o contexto como delegado; nesse contexto o Kanban CLI
# recusa qualquer mutacao. Confiar no pino e pior que falhar: escreveria no board
# errado. O smoke invoca o binario com esse ambiente limpo (HERMES_HOME e
# HERMES_KANBAN_HOME o script fixa logo abaixo).
smoke_cli() {
  env -u HERMES_DELEGATED_CHILD_CONTEXT \
      -u HERMES_KANBAN_DB \
      -u HERMES_KANBAN_BOARD \
      -u HERMES_KANBAN_TASK \
      -u HERMES_KANBAN_WORKSPACE \
      -u HERMES_KANBAN_WORKSPACES_ROOT \
      -u HERMES_KANBAN_BRANCH \
      "$@"
}

run_smoke_kanban() {
  local out rc created id json status err before after
  out=$(kanban_smoke boards create smoke 2>&1) \
    || fail "SMOKE FAIL kanban (boards create): $out"

  before=$(kanban_smoke list 2>&1) \
    || fail "SMOKE FAIL kanban (list antes do placeholder): $before"
  out=$(kanban_smoke create "probe placeholder" --completion-contract owner/repo 2>&1)
  rc=$?
  # exit 2: hermes_cli/kanban.py:381-383 no head do fork (except ValueError -> _err(..., 2)).
  # O smoke roda pos-update, contra o codigo instalado, nunca contra o v0.23.5 (que devolveria 1).
  [ "$rc" -eq 2 ] || fail "SMOKE FAIL kanban (placeholder deveria recusar com exit 2, veio $rc)"
  case $out in
    *"is the documentation placeholder"*) : ;;
    *) fail "SMOKE FAIL kanban (mensagem de placeholder ausente): $out" ;;
  esac
  after=$(kanban_smoke list 2>&1) \
    || fail "SMOKE FAIL kanban (list depois do placeholder): $after"
  [ "$after" = "$before" ] \
    || fail "SMOKE FAIL kanban (placeholder criou tarefa: list mudou)"
  case $after in
    *"probe placeholder"*) fail "SMOKE FAIL kanban (placeholder aparece na list): $after" ;;
  esac

  created=$(kanban_smoke create "probe pr" --completion-contract SoftwareBeesy/hermes-agent 2>&1) \
    || fail "SMOKE FAIL kanban (create real): $created"
  case $created in
    *"Created t_"*) id=${created#*Created }; id=${id%%[[:space:]]*} ;;
    *) fail "SMOKE FAIL kanban (id nao encontrado): $created" ;;
  esac

  out=$(kanban_smoke complete "$id" --result "smoke" 2>&1)
  rc=$?
  [ "$rc" -ne 0 ] || fail "SMOKE FAIL kanban (complete sem PR deveria falhar)"

  json=$(kanban_smoke show "$id" --json 2>&1) \
    || fail "SMOKE FAIL kanban (show --json): $json"
  status=$(printf '%s' "$json" | python3 -c \
    'import json,sys; print(json.load(sys.stdin)["task"]["status"])' 2>/dev/null) \
    || fail "SMOKE FAIL kanban (json invalido)"
  err=$(printf '%s' "$json" | python3 -c \
    'import json,sys; print(json.load(sys.stdin)["task"].get("last_failure_error") or "")' 2>/dev/null) \
    || fail "SMOKE FAIL kanban (json invalido)"
  case $status in
    done|cancelled) fail "SMOKE FAIL kanban (tarefa sem PR terminou: $status)" ;;
  esac
  case $err in
    *"PR acceptance missing"*) : ;;
    *) fail "SMOKE FAIL kanban (last_failure_error sem PR acceptance): $err" ;;
  esac

  kanban_smoke archive "$id" >/dev/null 2>&1 || true
  log "kanban: placeholder recusado; PR acceptance ausente; status=$status"
}

run_smoke_hooks() {
  local hooksdir out
  hooksdir=$SMOKE_HOOKS/hooks
  mkdir -p "$hooksdir" || fail "SMOKE FAIL estado (nao criei $hooksdir)"
  cat >"$hooksdir/deny.sh" <<'HOOK'
#!/bin/sh
printf '%s\n' '{"action":"block","message":"smoke deny"}'
HOOK
  cat >"$hooksdir/silent.sh" <<'HOOK'
#!/bin/sh
exit 0
HOOK
  chmod +x "$hooksdir/deny.sh" "$hooksdir/silent.sh"
  cat >"$SMOKE_HOOKS/config.yaml" <<EOF
hooks:
  pre_tool_call:
    - command: $hooksdir/deny.sh
    - command: $hooksdir/silent.sh
EOF
  out=$(hooks_smoke pre_tool_call --for-tool terminal 2>&1) \
    || fail "SMOKE FAIL hooks (hooks test falhou): $out"
  case $out in
    *"smoke deny"*) : ;;
    *) fail "SMOKE FAIL hooks (hook de bloqueio nao apareceu): $out" ;;
  esac
  case $out in
    *"contributed nothing"*) : ;;
    *) fail "SMOKE FAIL hooks (hook silencioso nao liberou): $out" ;;
  esac
  log "hooks: pre_tool_call bloqueia e hook silencioso libera"
}

smoke_paused() {
  smoke_paths
  run_smoke_kanban
  run_smoke_hooks
}

smoke_resumed() {
  smoke_paths
  local out
  out=$(HERMES_HOME="$HERMES_HOME_DIR" "$HERMES_BIN" --version 2>&1) \
    || fail "SMOKE FAIL version (--version falhou): $out"
  log "version: $out"
  out=$(kanban_smoke boards create smoke 2>&1) \
    || fail "SMOKE FAIL kanban (boards create apos resume): $out"
  kanban_smoke list >/dev/null 2>&1 \
    || fail "SMOKE FAIL kanban (list apos resume)"
  hooks_smoke pre_llm_call >/dev/null 2>&1 \
    || fail "SMOKE FAIL hooks (pre_llm_call apos resume)"
  log "kanban: list ok; hooks: pre_llm_call ok"
}

print_smoke_plan() {
  log "PLANO DE SMOKE"
  log "  install-dir:   $INSTALL_DIR"
  log "  hermes-home:   $HERMES_HOME_DIR"
  log "  hermes-bin:    $HERMES_BIN"
  log "  profile:       $PROFILE"
  log "  estado:        $(state_file)"
  if [ -f "$HERMES_HOME_DIR/ESTOP" ]; then
    log "  1. fase pausada: kanban (placeholder recusado, PR acceptance ausente)"
    log "  2. hooks pre_tool_call (bloqueia + silencioso libera)"
  else
    log "  1. fase retomada: --version, kanban list, hooks pre_llm_call"
  fi
}

do_smoke() {
  load_state_paths
  resolve_hermes_bin
  trap cleanup_smoke EXIT
  local sf st_sha self_sha expected
  sf=$(state_file)
  st_sha=$(state_get "$sf" script_sha256)
  self_sha=$(sha256_file "$0")
  expected=${RUNBOOK_SHA256:-}
  if [ -n "$expected" ] && [ "$expected" != "$self_sha" ]; then
    abort "workdir desatualizado: RUNBOOK_SHA256 != sha do script"
  fi
  # O texto do abort difere do --apply de proposito: o --smoke nao executa pause,
  # entao nao ha frota a re-pausar; a clausula da pausa so vale no ramo idempotente.
  if [ -z "$st_sha" ]; then
    abort "estado sem script_sha256 em $sf (procedencia desconhecida); grave script_sha256=$(sha256_file "$0") no estado ou apague o arquivo para refazer o apply do zero"
  fi
  if [ "$st_sha" != "$self_sha" ]; then
    abort "sha do script diverge do estado (script editado apos o apply)"
  fi
  # Assimetria de --dry-run: aqui o gate de script_sha256 roda ANTES de imprimir o
  # plano (--smoke --dry-run sobre estado legado aborta); o --apply --dry-run sai
  # antes dos gates e imprime o plano. E escolha fail-closed, nao acidente.
  if [ "$DRY_RUN" -eq 1 ]; then
    print_smoke_plan
    log "DRY-RUN: nada foi mutado"
    exit 0
  fi
  if [ -f "$HERMES_HOME_DIR/ESTOP" ]; then
    smoke_paused
  else
    smoke_resumed
  fi
  log "SMOKE OK"
}

do_resume() {
  load_state_paths
  resolve_hermes_bin
  trap cleanup_smoke EXIT
  local out
  if [ "$DRY_RUN" -eq 1 ]; then
    log "PLANO DE RESUME"
    log "  install-dir:   $INSTALL_DIR"
    log "  hermes-home:   $HERMES_HOME_DIR"
    log "  hermes-bin:    $HERMES_BIN"
    log "  profile:       $PROFILE"
    log "  estado:        $(state_file)"
    log "  1. hermes resume (remove ESTOP)"
    log "  2. smoke pos-resume: --version, kanban list, hooks pre_llm_call"
    log "DRY-RUN: nada foi mutado"
    exit 0
  fi
  out=$(run_hermes resume 2>&1) || fail "hermes resume falhou: $out"
  [ ! -f "$HERMES_HOME_DIR/ESTOP" ] || fail "resume nao removeu $HERMES_HOME_DIR/ESTOP"
  smoke_resumed
  log "RESUME OK"
}

case $MODE in
  apply) do_apply ;;
  smoke) do_smoke ;;
  resume) do_resume ;;
  *) abort "verbo desconhecido: $MODE" ;;
esac
