#!/usr/bin/env bash
# Desfaz a publicacao do painel feita por painel-deploy.sh, a partir do backup
# verificado gravado por ele (web_dist + temas + plugins). Sem backup legivel a
# operacao e no-op: imprime "nada a desfazer" e sai 0 (idempotente).
#
# Contrato do executor: /bin/bash painel-deploy-rollback.sh <flags>
#   (sem verbo)                  restaura o backup
#   --smoke                      delega ao painel-deploy.sh --smoke (mesmo diretorio)
#   --dry-run                    imprime o que restauraria, sem escrever
#   --resume                     aceito (no-op)
#
# Exit: 0 ok (inclusive nada a desfazer), 2 precondicao/uso, 3 falha operacional.
# Fala somente bash builtins + python3 + coreutils + tar.
set -uo pipefail

DEFAULT_INSTALL_DIR=/home/beesy/.hermes/hermes-agent
DEFAULT_HERMES_HOME=/home/beesy/.hermes
DEFAULT_PORT=9120

ALVO=${RUNBOOK_PROFILE:-prod}
INSTALL_DIR=$DEFAULT_INSTALL_DIR
HERMES_HOME_DIR=$DEFAULT_HERMES_HOME
PORT=$DEFAULT_PORT
BACKUP_DIR=
BACKUP_DIR_SET=0
DRY_RUN=0
SMOKE_MODE=0
VERSAO=

DETALHES=""
RESTORED_WEB_SHA=""
RESTORED_THEMES=""
RESTORED_PLUGINS=""
VERDICT=ok

log() { printf '%s\n' "$*" >&2; }
abort() { printf 'ABORT: %s\n' "$*" >&2; exit 2; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 3; }

usage() {
  cat <<'EOF'
Usage: painel-deploy-rollback.sh [--smoke] [--dry-run] [flags]

Flags:
  --alvo prod|lab        perfil do alvo (default: $RUNBOOK_PROFILE ou prod)
  --install-dir DIR      instalacao do Hermes (default: /home/beesy/.hermes/hermes-agent)
  --hermes-home DIR      HERMES_HOME do alvo (default: /home/beesy/.hermes)
  --port N               porta do dashboard (default: 9120)
  --backup-dir DIR       backup a restaurar (default: le <hermes-home>/backups/painel/ULTIMO)
  --versao TEXTO         rotulo de versao no relatorio
  --dry-run              imprime o plano, sem escrever
  --smoke                delega ao painel-deploy.sh --smoke
  --resume               aceito (no-op)
EOF
}

need_value() {
  [ "$#" -ge 2 ] || abort "faltou valor para $1"
}

while [ "$#" -gt 0 ]; do
  opt=$1
  case $opt in
    --alvo|--install-dir|--hermes-home|--port|--backup-dir|--versao)
      need_value "$opt" "$@"
      val=$2
      case $opt in
        --alvo) ALVO=$val ;;
        --install-dir) INSTALL_DIR=$val ;;
        --hermes-home) HERMES_HOME_DIR=$val ;;
        --port) PORT=$val ;;
        --backup-dir) BACKUP_DIR=$val; BACKUP_DIR_SET=1 ;;
        --versao) VERSAO=$val ;;
      esac
      shift 2
      continue
      ;;
    --dry-run) DRY_RUN=1; shift; continue ;;
    --smoke) SMOKE_MODE=1; shift; continue ;;
    --resume) shift; continue ;;
    -h|--help) usage; exit 0 ;;
    *) abort "argumento desconhecido: $opt" ;;
  esac
done

case $ALVO in
  prod|lab) : ;;
  *) abort "alvo invalido: $ALVO (esperado prod|lab)" ;;
esac
[[ "$PORT" =~ ^[0-9]{2,5}$ ]] || abort "porta invalida: $PORT"

deploy_script() {
  local dir candidate
  dir=$(dirname "$0")
  candidate=$dir/painel-deploy.sh
  [ -f "$candidate" ] || candidate=$PWD/ops/runbooks/painel-deploy.sh
  [ -f "$candidate" ] || abort "script principal nao encontrado: painel-deploy.sh"
  printf '%s' "$candidate"
}

if [ "$SMOKE_MODE" -eq 1 ]; then
  exec /bin/bash "$(deploy_script)" --smoke --install-dir "$INSTALL_DIR" \
    --hermes-home "$HERMES_HOME_DIR" --port "$PORT" --alvo "$ALVO"
fi

mark_detail() {
  DETALHES="${DETALHES}$1"$'\n'
}

emit_json() {
  RUNBOOK_ALVO="$ALVO" RUNBOOK_VERDICT="$VERDICT" RUNBOOK_DRY="$([ "$DRY_RUN" -eq 1 ] && echo true || echo false)" \
  RUNBOOK_VERSAO="$VERSAO" RUNBOOK_BKP="$BACKUP_DIR" RUNBOOK_WEB="$RESTORED_WEB_SHA" \
  RUNBOOK_THEMES="$RESTORED_THEMES" RUNBOOK_PLUGINS="$RESTORED_PLUGINS" RUNBOOK_DETALHES="$DETALHES" \
  python3 - <<'PY'
import json
import os


def env(name):
    return os.environ.get(name, "")


def lines(name):
    raw = env(name)
    return [x for x in raw.split("\n") if x]


data = {
    "runbook": "painel-deploy-rollback",
    "alvo": env("RUNBOOK_ALVO"),
    "verdict": env("RUNBOOK_VERDICT"),
    "dry_run": env("RUNBOOK_DRY") == "true",
    "versao": env("RUNBOOK_VERSAO"),
    "bkp": env("RUNBOOK_BKP"),
    "web_dist": {"index_sha256": env("RUNBOOK_WEB")},
    "temas": lines("RUNBOOK_THEMES"),
    "plugins": lines("RUNBOOK_PLUGINS"),
    "detalhes": lines("RUNBOOK_DETALHES"),
}
print(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
PY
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

sha8() {
  local s
  s=$(sha256_file "$1" 2>/dev/null) || { printf ''; return 0; }
  printf '%s' "${s:0:8}"
}

resolve_backup() {
  if [ "$BACKUP_DIR_SET" -eq 0 ]; then
    local ultimo=$HERMES_HOME_DIR/backups/painel/ULTIMO
    if [ -f "$ultimo" ]; then
      BACKUP_DIR=$(head -n 1 "$ultimo" 2>/dev/null || true)
    fi
  fi
  [ -n "$BACKUP_DIR" ] || return 1
  [ -d "$BACKUP_DIR" ] || return 1
  [ -f "$BACKUP_DIR/META.json" ] || return 1
  [ -f "$BACKUP_DIR/ROLLED_BACK" ] && return 2
  return 0
}

meta_index_sha() {
  python3 - "$BACKUP_DIR/META.json" <<'PY'
import json
import sys
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        data = json.load(fh)
except Exception:
    sys.exit(0)
value = data.get("web_dist_index_sha256")
if isinstance(value, str):
    print(value)
PY
}

nada_a_desfazer() {
  VERDICT="nada a desfazer"
  log "nada a desfazer (backup ausente, ilegivel ou ja revertido)"
  emit_json
  exit 0
}

read_installed_plugins() {
  local f=$BACKUP_DIR/plugins-instalados.txt
  [ -f "$f" ] || return 0
  grep -E '^[A-Za-z0-9._-]+$' "$f" 2>/dev/null || true
}

print_plan() {
  log "PLANO DE PAINEL DEPLOY ROLLBACK"
  log "  alvo:          $ALVO"
  log "  install-dir:   $INSTALL_DIR"
  log "  hermes-home:   $HERMES_HOME_DIR"
  log "  backup:        $BACKUP_DIR"
  log "  versao:        $VERSAO"
  if [ -f "$BACKUP_DIR/AUSENTE-web_dist.txt" ]; then
    log "  web_dist:      remover (o deploy o criou; backup marcado AUSENTE)"
  else
    log "  web_dist:      mover atual para web_dist.rollback-<ts> e extrair web_dist.tar.gz"
  fi
  if [ -f "$BACKUP_DIR/AUSENTE-dashboard-themes.txt" ]; then
    log "  temas:         remover beebot.yaml/beebot-escuro.yaml (backup AUSENTE)"
  else
    log "  temas:         restaurar dashboard-themes.tar.gz"
  fi
  local p
  p=$(read_installed_plugins)
  if [ -n "$p" ]; then
    local name
    while IFS= read -r name; do
      [ -n "$name" ] && log "  plugin:        remover $name"
    done <<<"$p"
  fi
  [ -f "$BACKUP_DIR/plugins.tar.gz" ] && log "  plugins:       reextrair plugins.tar.gz" \
    || log "  plugins:       sem plugins.tar.gz no backup"
}

ts_utc() { date -u +%Y%m%dT%H%M%SZ; }

restore_web_dist() {
  local webdist=$INSTALL_DIR/hermes_cli/web_dist evidence ts expected actual
  if [ -f "$BACKUP_DIR/AUSENTE-web_dist.txt" ]; then
    rm -rf "$webdist" || fail "nao removi web_dist"
    RESTORED_WEB_SHA=""
    log "web_dist: removido (estava ausente antes do deploy)"
    return 0
  fi
  [ -f "$BACKUP_DIR/web_dist.tar.gz" ] || fail "web_dist.tar.gz ausente no backup"
  ts=$(ts_utc)
  evidence=$BACKUP_DIR/web_dist.rollback-$ts
  mkdir -p "$INSTALL_DIR/hermes_cli" || fail "nao criei hermes_cli"
  if [ -d "$webdist" ]; then
    rm -rf "$evidence"
    mv "$webdist" "$evidence" || fail "nao movi web_dist para evidencia"
  fi
  tar -xzf "$BACKUP_DIR/web_dist.tar.gz" -C "$INSTALL_DIR/hermes_cli" \
    || fail "extracao de web_dist.tar.gz falhou"
  [ -f "$webdist/index.html" ] || fail "web_dist restaurado sem index.html"
  expected=$(meta_index_sha)
  actual=$(sha256_file "$webdist/index.html")
  if [ -n "$expected" ] && [ "$expected" != "$actual" ]; then
    fail "index.html restaurado (${actual:0:8}) != META.json (${expected:0:8})"
  fi
  RESTORED_WEB_SHA=$actual
  log "web_dist: restaurado index sha=${actual:0:8}"
}

restore_themes() {
  local dst=$HERMES_HOME_DIR/dashboard-themes ts evidence
  if [ -f "$BACKUP_DIR/AUSENTE-dashboard-themes.txt" ]; then
    rm -f "$dst/beebot.yaml" "$dst/beebot-escuro.yaml" 2>/dev/null || true
    RESTORED_THEMES="beebot.yaml:removido"$'\n'"beebot-escuro.yaml:removido"
    log "temas: removidos (estavam ausentes antes do deploy)"
    return 0
  fi
  [ -f "$BACKUP_DIR/dashboard-themes.tar.gz" ] || { mark_detail "dashboard-themes.tar.gz ausente"; return 0; }
  ts=$(ts_utc)
  evidence=$BACKUP_DIR/dashboard-themes.rollback-$ts
  if [ -d "$dst" ]; then
    rm -rf "$evidence"
    mv "$dst" "$evidence" || fail "nao movi dashboard-themes para evidencia"
  fi
  tar -xzf "$BACKUP_DIR/dashboard-themes.tar.gz" -C "$HERMES_HOME_DIR" \
    || fail "extracao de dashboard-themes.tar.gz falhou"
  RESTORED_THEMES="beebot.yaml:restaurado"$'\n'"beebot-escuro.yaml:restaurado"
  log "temas: restaurados de dashboard-themes.tar.gz"
}

restore_plugins() {
  local name
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    rm -rf "$HERMES_HOME_DIR/plugins/$name" || fail "nao removi plugin $name"
    RESTORED_PLUGINS="${RESTORED_PLUGINS}$name:removido"$'\n'
    log "plugin $name: removido"
  done <<<"$(read_installed_plugins)"
  if [ -f "$BACKUP_DIR/plugins.tar.gz" ]; then
    mkdir -p "$HERMES_HOME_DIR/plugins" || fail "nao criei plugins/"
    tar -xzf "$BACKUP_DIR/plugins.tar.gz" -C "$HERMES_HOME_DIR" \
      || fail "extracao de plugins.tar.gz falhou"
    log "plugins: reextraidos de plugins.tar.gz"
  fi
}

rescan_plugins() {
  local code
  code=$(curl -sS -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/dashboard/plugins/rescan" 2>/dev/null || true)
  if [ "$code" = "200" ]; then
    log "rescan de plugins: 200"
  else
    log "rescan de plugins: ${code:-erro} (nao falha o rollback)"
    mark_detail "rescan de plugins devolveu ${code:-erro}"
  fi
}

resolve_backup
rb=$?
if [ "$rb" -ne 0 ]; then
  nada_a_desfazer
fi

if [ "$DRY_RUN" -eq 1 ]; then
  print_plan
  log "DRY-RUN: nada foi mutado"
  emit_json
  exit 0
fi

restore_web_dist
restore_themes
restore_plugins
rescan_plugins

printf '%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$BACKUP_DIR/ROLLED_BACK" \
  || fail "nao gravei ROLLED_BACK no backup"
ULTIMO=$HERMES_HOME_DIR/backups/painel/ULTIMO
if [ -f "$ULTIMO" ] && [ "$(head -n 1 "$ULTIMO" 2>/dev/null)" = "$BACKUP_DIR" ]; then
  rm -f "$ULTIMO" 2>/dev/null || true
fi

[ -n "$VERSAO" ] || VERSAO=$(meta_index_sha)
log "ROLLBACK OK web_dist=${RESTORED_WEB_SHA:0:8}"
emit_json