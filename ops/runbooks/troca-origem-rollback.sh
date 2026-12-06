#!/usr/bin/env bash
# Rollback do troca-origem: devolve o updater do Hermes ao upstream estavel v0.23.5.
# Volta deterministicamente pela tag (fetch + checkout), nao pelo canal `stable`
# (que sempre resolve a ultima release e ja aponta para v0.23.6).
#
# Contrato do executor: /bin/bash troca-origem-rollback.sh <flags>
#   (sem verbo)                  executa o rollback
#   --smoke                      delega ao troca-origem.sh --smoke
#   --resume                     delega ao troca-origem.sh --resume
#
# Exit: 0 ok, 2 precondicao/abort, 3 falha operacional.
# Fala somente bash builtins + python3 + coreutils (git e permitido).
set -uo pipefail

DEFAULT_INSTALL_DIR=/home/beesy/.hermes/hermes-agent
DEFAULT_HERMES_HOME=/home/beesy/.hermes
DEFAULT_FLEET_HOME=/home/beesy/.hermes
DEFAULT_TAG=v0.23.5
DEFAULT_EXPECT_COMMIT=a428f5344f777ccafe389c79d5b09384abef1437
DEFAULT_UPSTREAM_URL=https://github.com/NousResearch/hermes-agent.git
UPDATE_TIMEOUT=1500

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
TAG=$DEFAULT_TAG
EXPECT_COMMIT=$DEFAULT_EXPECT_COMMIT
EXPECT_COMMIT_SET=0
UPSTREAM_URL=$DEFAULT_UPSTREAM_URL

log() { printf '%s\n' "$*"; }
abort() { printf 'ABORT: %s\n' "$*" >&2; exit 2; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 3; }

need_value() {
  [ "$#" -ge 2 ] || abort "faltou valor para $1"
}

usage() {
  cat <<'EOF'
Usage: troca-origem-rollback.sh [--rollback] [--dry-run] [flags]

Flags:
  --install-dir DIR    clone git do Hermes (default: /home/beesy/.hermes/hermes-agent)
  --hermes-home DIR    HERMES_HOME da frota (default: /home/beesy/.hermes)
  --hermes-bin PATH    binario do hermes (default: <install>/.hermes/bin/hermes, senao PATH)
  --state-dir DIR      diretorio de estado (default: $PWD/.state)
  --profile lab|prod   perfil da frota (default: $RUNBOOK_PROFILE ou lab)
  --tag TAG            tag esperada (default: v0.23.5)
  --expect-commit SHA  commit esperado (default: a428f5344f777ccafe389c79d5b09384abef1437)
  --upstream-url URL   origem upstream (default: https://github.com/NousResearch/hermes-agent.git)
  --dry-run            apenas precondicoes + plano
EOF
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

main_script() {
  local dir candidate
  dir=$(dirname "$0")
  candidate=$dir/troca-origem.sh
  [ -f "$candidate" ] || candidate=$PWD/ops/runbooks/troca-origem.sh
  [ -f "$candidate" ] || abort "script principal nao encontrado"
  printf '%s' "$candidate"
}

for _arg in "$@"; do
  case $_arg in
    --smoke|--resume)
      exec /bin/bash "$(main_script)" "$@"
      ;;
  esac
done

while [ "$#" -gt 0 ]; do
  opt=$1
  case $opt in
    --rollback) shift; continue ;;
    --dry-run) DRY_RUN=1; shift; continue ;;
    --install-dir|--hermes-home|--hermes-bin|--state-dir|--profile|--tag|--expect-commit|--upstream-url)
      need_value "$opt" "$@"
      val=$2
      case $opt in
        --install-dir) INSTALL_DIR=$val; INSTALL_DIR_SET=1 ;;
        --hermes-home) HERMES_HOME_DIR=$val; HERMES_HOME_SET=1 ;;
        --hermes-bin) HERMES_BIN=$val; HERMES_BIN_SET=1 ;;
        --state-dir) STATE_DIR=$val; STATE_DIR_SET=1 ;;
        --profile) PROFILE=$val ;;
        --tag) TAG=$val ;;
        --expect-commit) EXPECT_COMMIT=$val; EXPECT_COMMIT_SET=1 ;;
        --upstream-url) UPSTREAM_URL=$val ;;
      esac
      shift 2
      continue
      ;;
    -h|--help) usage; exit 0 ;;
    *) abort "argumento desconhecido: $opt" ;;
  esac
done

[[ "$PROFILE" =~ ^[A-Za-z0-9_-]+$ ]] || abort "profile invalido: $PROFILE"

load_state_paths() {
  local sf
  sf=$(state_file)
  [ -f "$sf" ] || return 0
  if [ "$INSTALL_DIR_SET" -eq 0 ]; then
    local v
    v=$(state_get "$sf" install_dir)
    [ -n "$v" ] && INSTALL_DIR=$v
  fi
  if [ "$HERMES_HOME_SET" -eq 0 ]; then
    local v
    v=$(state_get "$sf" hermes_home)
    [ -n "$v" ] && HERMES_HOME_DIR=$v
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

preconditions() {
  [[ "$EXPECT_COMMIT" =~ ^[0-9a-f]{40}$ ]] \
    || abort "--expect-commit deve ser um sha de 40 hex (veio: ${EXPECT_COMMIT:-<vazio>})"
  [ -e "$INSTALL_DIR/.git" ] || abort "install-dir nao e um clone git: $INSTALL_DIR"
  git -C "$INSTALL_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 \
    || abort "install-dir nao e worktree git: $INSTALL_DIR"
  check_profile_guard
  [ -d "$HERMES_HOME_DIR" ] || abort "hermes-home nao existe: $HERMES_HOME_DIR"
  [ -f "$HERMES_HOME_DIR/config.yaml" ] || abort "hermes-home sem config.yaml: $HERMES_HOME_DIR"
}

# Usa o head_before do estado do --apply como expect-commit quando o operador nao
# passou --expect-commit explicito. Assim o rollback volta exatamente para o commit
# que estava em producao antes da troca, nao para "o que o canal stable resolver".
resolve_expect_from_state() {
  local sf hb
  [ "$EXPECT_COMMIT_SET" -eq 0 ] || return 0
  sf=$(state_file)
  [ -f "$sf" ] || return 0
  hb=$(state_get "$sf" head_before)
  [ -n "$hb" ] && EXPECT_COMMIT=$hb
  return 0
}

print_plan() {
  log "PLANO DE ROLLBACK"
  log "  install-dir:   $INSTALL_DIR"
  log "  hermes-home:   $HERMES_HOME_DIR"
  log "  hermes-bin:    $HERMES_BIN"
  log "  profile:       $PROFILE"
  log "  estado:        $(state_file)"
  log "  upstream:      $UPSTREAM_URL"
  log "  tag:           $TAG"
  log "  expect-commit: $EXPECT_COMMIT"
  log "  1. fetch da tag $TAG (atualiza a ref local e baixa objetos) e confere refs/tags/$TAG^{commit} == expect-commit (divergencia aborta com exit 2 sem tocar em HEAD/origin/worktree nem pause/update/pm repair)"
  log "  2. pause (idempotente) + ESTOP"
  log "  3. git remote set-url origin $UPSTREAM_URL"
  log "  4. git checkout --force --detach refs/tags/$TAG^{commit} (modificacoes rastreadas no install-dir serao descartadas) + status --porcelain limpo"
  log "  5. hermes pm repair (dep env casa com o lockfile antigo)"
  log "  6. prova: describe == $TAG, --version contem 0.23.5, HEAD == expect-commit"
  log "  7. hermes update --set-channel stable (so registra o canal; nao puxa 0.23.6)"
  log "  8. resume + smoke pos-resume (RESUME OK)"
}

# Busca a tag no upstream e exige que ela resolva para o expect-commit. Roda antes
# de pause/set-url/checkout: divergencia aborta com exit 2 sem tocar em HEAD, origin
# ou worktree, e sem pause, update nem pm repair. O fetch da tag vem antes da
# checagem, e o --force dele atualiza a ref local e baixa objetos no clone —
# benigno, e e assim que a prova e feita.
fetch_and_verify_tag() {
  local tag_commit
  git -C "$INSTALL_DIR" fetch --force "$UPSTREAM_URL" \
    "+refs/tags/$TAG:refs/tags/$TAG" >/dev/null 2>&1 \
    || abort "fetch da tag $TAG falhou (upstream $UPSTREAM_URL)"
  tag_commit=$(git -C "$INSTALL_DIR" rev-parse "refs/tags/$TAG^{commit}" 2>/dev/null || true)
  [ -n "$tag_commit" ] || abort "tag $TAG nao resolve para um commit"
  [ "$tag_commit" = "$EXPECT_COMMIT" ] \
    || abort "tag $TAG -> $tag_commit != expect-commit $EXPECT_COMMIT (abortado: HEAD/origin/worktree intactos, sem pause/update/pm repair)"
}

checkout_tag() {
  git -C "$INSTALL_DIR" checkout -q --force --detach "refs/tags/$TAG^{commit}" \
    || fail "git checkout $TAG falhou"
  [ -z "$(git -C "$INSTALL_DIR" status --porcelain 2>/dev/null)" ] \
    || fail "worktree sujo apos checkout de $TAG"
}

pm_repair() {
  local out rc
  out=$(timeout "$UPDATE_TIMEOUT" env HERMES_HOME="$HERMES_HOME_DIR" \
    "$HERMES_BIN" pm repair 2>&1)
  rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '%s\n' "$out" >&2
    fail "hermes pm repair falhou (rc=$rc)"
  fi
}

# O canal nao e o que traz o codigo de volta (stable ja aponta para v0.23.6). Aqui
# so restauramos o registro do canal; nunca rodamos `hermes update` sem --set-channel.
restore_channel() {
  local out rc
  out=$(timeout "$UPDATE_TIMEOUT" env HERMES_HOME="$HERMES_HOME_DIR" \
    "$HERMES_BIN" update --set-channel stable 2>&1)
  rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '%s\n' "$out" >&2
    fail "restaurar canal stable falhou (rc=$rc)"
  fi
}

resume_and_smoke() {
  local -a resume_args
  resume_args=(--resume --state-dir "$STATE_DIR" --profile "$PROFILE" \
    --install-dir "$INSTALL_DIR" --hermes-home "$HERMES_HOME_DIR")
  [ -n "$HERMES_BIN" ] && resume_args+=(--hermes-bin "$HERMES_BIN")
  trap cleanup_smoke EXIT
  /bin/bash "$(main_script)" "${resume_args[@]}" \
    || fail "resume + smoke falhou"
}

verify_back() {
  local head out desc version
  head=$(git -C "$INSTALL_DIR" rev-parse HEAD 2>/dev/null || true)
  [ "$head" = "$EXPECT_COMMIT" ] \
    || fail "HEAD ($head) != expect-commit ($EXPECT_COMMIT)"
  desc=$(git -C "$INSTALL_DIR" describe --tags HEAD 2>/dev/null || true)
  [ "$desc" = "$TAG" ] || fail "describe ($desc) != $TAG"
  version=${TAG#v}
  out=$(run_hermes --version 2>&1) || fail "hermes --version falhou: $out"
  case $out in
    *"$version"*) : ;;
    *) fail "hermes --version nao contem $version: $out" ;;
  esac
  [ -z "$(git -C "$INSTALL_DIR" status --porcelain 2>/dev/null)" ] \
    || fail "worktree sujo apos rollback"
  log "prova: HEAD=$head tag=$desc"
}

do_rollback() {
  load_state_paths
  resolve_expect_from_state
  resolve_hermes_bin
  preconditions

  local sf cur_origin cur_head
  sf=$(state_file)
  mkdir -p "$STATE_DIR" || fail "nao criei $STATE_DIR"
  cur_origin=$(git -C "$INSTALL_DIR" remote get-url origin 2>/dev/null || true)
  cur_head=$(git -C "$INSTALL_DIR" rev-parse HEAD 2>/dev/null || true)

  if [ "$cur_origin" = "$UPSTREAM_URL" ] && [ "$cur_head" = "$EXPECT_COMMIT" ]; then
    log "ROLLBACK JA APLICADO origin=$cur_origin head=$cur_head"
    if [ "$DRY_RUN" -eq 0 ] && [ -f "$HERMES_HOME_DIR/ESTOP" ]; then
      log "ESTOP pendente: retomando a frota antes de reportar sucesso"
      resume_and_smoke
      log "ROLLBACK OK head=$cur_head tag=$TAG"
    fi
    exit 0
  fi

  if [ "$DRY_RUN" -eq 1 ]; then
    print_plan
    log "DRY-RUN: nada foi mutado"
    exit 0
  fi

  # Prova da tag antes de qualquer mutacao: pause, set-url e checkout so depois.
  fetch_and_verify_tag

  local out
  out=$(run_hermes pause 2>&1) || fail "hermes pause falhou: $out"
  [ -f "$HERMES_HOME_DIR/ESTOP" ] || fail "pause nao criou $HERMES_HOME_DIR/ESTOP"

  if git -C "$INSTALL_DIR" remote get-url origin >/dev/null 2>&1; then
    git -C "$INSTALL_DIR" remote set-url origin "$UPSTREAM_URL" \
      || fail "git remote set-url falhou"
  else
    git -C "$INSTALL_DIR" remote add origin "$UPSTREAM_URL" \
      || fail "git remote add origin falhou"
  fi

  checkout_tag
  pm_repair
  verify_back
  restore_channel

  local head_after
  head_after=$(git -C "$INSTALL_DIR" rev-parse HEAD 2>/dev/null || true)
  state_set "$sf" phase rolled-back origin "$UPSTREAM_URL" head_after "$head_after" \
    upstream_url "$UPSTREAM_URL" tag "$TAG" expect_commit "$EXPECT_COMMIT" \
    paused false rolled_back_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)"

  resume_and_smoke

  log "ROLLBACK OK head=$head_after tag=$TAG"
}

do_rollback
