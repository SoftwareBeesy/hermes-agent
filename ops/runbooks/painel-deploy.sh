#!/usr/bin/env bash
# Publica o painel do dashboard do Bee.Bot com backup verificado antes de escrever.
# Instala web_dist (build do repositorio ou arvore pronta), temas e plugins de
# dashboard, sempre a partir do kit em <kit-dir>/kit/dashboard-*. O dashboard serve
# <install-dir>/hermes_cli/web_dist a cada request, entao nao reinicia servico.
#
# Contrato do executor: /bin/bash painel-deploy.sh <flags>
#   (sem verbo)                  aplica (build/copia + temas + plugins + smoke)
#   --smoke                      verifica os endpoints e o asset servido (nao depende de git)
#   --dry-run                    imprime o plano, sem criar backup e sem tocar em arquivo
#
# Exit: 0 ok, 2 precondicao/uso (nada foi escrito), 3 falha operacional.
# Fala somente bash builtins + python3 + coreutils + tar (git e permitido para o HEAD).
set -uo pipefail

DEFAULT_INSTALL_DIR=/home/beesy/.hermes/hermes-agent
DEFAULT_HERMES_HOME=/home/beesy/.hermes
DEFAULT_PORT=9120
DEFAULT_KIT_DIR=/home/beesy/Projetos/Cursor/bee.bot
DEFAULT_TEMA_ATIVO=beebot
MIN_DISK_KIB=2097152   # 2 GiB

ALVO=${RUNBOOK_PROFILE:-prod}
INSTALL_DIR=$DEFAULT_INSTALL_DIR
HERMES_HOME_DIR=$DEFAULT_HERMES_HOME
PORT=$DEFAULT_PORT
KIT_DIR=$DEFAULT_KIT_DIR
EXPECT_HEAD=
DIST_SRC=
BACKUP_DIR=
BACKUP_DIR_SET=0
VERSAO=
VERSAO_SET=0
TEMA_ATIVO=$DEFAULT_TEMA_ATIVO
SEM_PLUGINS=0
DRY_RUN=0
SMOKE_MODE=0

WEB_BUILD_FILE=scripts/build/web.mjs

PLUGINS_INSTALADOS=""
PLUGINS_IGUAIS=""
DETALHES=""
ACTIVE_MEASURED=""
WEB_BUILD_STATUS=""
WEB_ANTES=""
WEB_DEPOIS=""

log() { printf '%s\n' "$*" >&2; }
abort() { printf 'ABORT: %s\n' "$*" >&2; exit 2; }
fail() { printf 'FAIL: %s\n' "$*" >&2; exit 3; }

usage() {
  cat <<'EOF'
Usage: painel-deploy.sh [--smoke|--dry-run] [flags]

Publica o painel do dashboard (web_dist + temas + plugins) a partir do kit.

Flags:
  --alvo prod|lab        perfil do alvo (default: $RUNBOOK_PROFILE ou prod)
  --install-dir DIR      clone/instalacao do Hermes (default: /home/beesy/.hermes/hermes-agent)
  --hermes-home DIR      HERMES_HOME do alvo (default: /home/beesy/.hermes)
  --port N               porta do dashboard (default: 9120)
  --kit-dir DIR          checkout do bee.bot com kit/dashboard-* (default: /home/beesy/Projetos/Cursor/bee.bot)
  --expect-head SHA      commit esperado no install-dir (obrigatorio ao aplicar)
  --dist-src DIR         instala arvore pronta em vez de buildar
  --backup-dir DIR       diretorio do backup (default: <hermes-home>/backups/painel/<UTC>)
  --sem-plugins          segue sem instalar plugins (registra o motivo)
  --versao TEXTO         rotulo de versao (default: git HEAD do install-dir)
  --tema-ativo NOME      tema esperado no smoke (default: beebot, so leitura)
  --dry-run              imprime o plano sem mutar nada
  --smoke                verifica o dashboard servido (sem git)
EOF
}

need_value() {
  [ "$#" -ge 2 ] || abort "faltou valor para $1"
}

while [ "$#" -gt 0 ]; do
  opt=$1
  case $opt in
    --alvo|--install-dir|--hermes-home|--port|--kit-dir|--expect-head|--dist-src|--backup-dir|--versao|--tema-ativo)
      need_value "$opt" "$@"
      val=$2
      case $opt in
        --alvo) ALVO=$val ;;
        --install-dir) INSTALL_DIR=$val ;;
        --hermes-home) HERMES_HOME_DIR=$val ;;
        --port) PORT=$val ;;
        --kit-dir) KIT_DIR=$val ;;
        --expect-head) EXPECT_HEAD=$val ;;
        --dist-src) DIST_SRC=$val ;;
        --backup-dir) BACKUP_DIR=$val; BACKUP_DIR_SET=1 ;;
        --versao) VERSAO=$val; VERSAO_SET=1 ;;
        --tema-ativo) TEMA_ATIVO=$val ;;
      esac
      shift 2
      continue
      ;;
    --sem-plugins) SEM_PLUGINS=1; shift; continue ;;
    --dry-run) DRY_RUN=1; shift; continue ;;
    --apply|apply) shift; continue ;;
    --smoke) SMOKE_MODE=1; shift; continue ;;
    -h|--help) usage; exit 0 ;;
    *) abort "argumento desconhecido: $opt" ;;
  esac
done

case $ALVO in
  prod|lab) : ;;
  *) abort "alvo invalido: $ALVO (esperado prod|lab)" ;;
esac
[[ "$PORT" =~ ^[0-9]{2,5}$ ]] || abort "porta invalida: $PORT"

if [ "$BACKUP_DIR_SET" -eq 0 ]; then
  BACKUP_DIR="$HERMES_HOME_DIR/backups/painel/$(date -u +%Y%m%dT%H%M%SZ)"
fi

resolve_versao() {
  if [ "$VERSAO_SET" -eq 1 ] && [ -n "$VERSAO" ]; then
    return 0
  fi
  if [ -n "${RUNBOOK_VERSION:-}" ]; then
    VERSAO=$RUNBOOK_VERSION
    return 0
  fi
  local head
  head=$(git -C "$INSTALL_DIR" rev-parse HEAD 2>/dev/null || true)
  if [ -n "$head" ]; then
    VERSAO=$head
  else
    VERSAO=HEAD
  fi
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
  s=$(sha256_file "$1" 2>/dev/null) || { printf '%s' ""; return 0; }
  printf '%s' "${s:0:8}"
}

check_tools() {
  local t
  for t in python3 tar curl sha256sum; do
    command -v "$t" >/dev/null 2>&1 || abort "ferramenta ausente no PATH: $t"
  done
}

check_disk() {
  local line avail _rest _fs _blocks _used
  line=$(df -Pk "$HERMES_HOME_DIR" 2>/dev/null | tail -n 1) || abort "df falhou em $HERMES_HOME_DIR"
  read -r _fs _blocks _used avail _rest <<<"$line"
  case $avail in
    ''|*[!0-9]*) abort "saida inesperada do df: $line" ;;
  esac
  [ "$avail" -ge "$MIN_DISK_KIB" ] \
    || abort "espaco livre insuficiente em $HERMES_HOME_DIR: ${avail} KiB < 2 GiB"
}

validate_kit_themes() {
  local name
  for name in beebot.yaml beebot-escuro.yaml; do
    [ -f "$KIT_DIR/kit/dashboard-themes/$name" ] \
      || abort "tema ausente no kit: $KIT_DIR/kit/dashboard-themes/$name"
  done
}

PLUGIN_DIRS=""

validate_kit_plugins() {
  local base base_real d name manifest plugin_real dash_real
  base=$KIT_DIR/kit/dashboard-plugins
  if [ "$SEM_PLUGINS" -eq 1 ]; then
    log "plugins: --sem-plugins declarado (nada sera instalado)"
    return 0
  fi
  if [ ! -d "$base" ] || [ -z "$(ls -A "$base" 2>/dev/null)" ]; then
    abort "plugins ausentes no kit: $base nao existe ou esta vazio; declare --sem-plugins para publicar sem plugins"
  fi
  base_real=$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$base") \
    || abort "nao resolvi realpath de $base"
  for d in "$base"/*/; do
    [ -d "$d" ] || continue
    name=$(basename "$d")
    plugin_real=$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$d") \
      || abort "nao resolvi realpath de $d"
    case $plugin_real in
      "$base_real"/*) : ;;
      *) abort "plugin fora do kit: $name -> $plugin_real" ;;
    esac
    dash_real=$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$d/dashboard") \
      || abort "nao resolvi realpath de $d/dashboard"
    case $dash_real in
      "$plugin_real"/*) : ;;
      *) abort "dashboard fora do plugin: $name -> $dash_real" ;;
    esac
    manifest=$d/dashboard/manifest.json
    [ -f "$manifest" ] || abort "plugin $name sem $manifest"
    python3 - "$manifest" "$d" <<'PY' || abort "manifest de plugin invalido: $manifest"
import json
import os
import sys

path, base = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as fh:
    data = json.load(fh)
for key in ("name", "label"):
    if not isinstance(data.get(key), str) or not data[key]:
        raise SystemExit(f"campo obrigatorio ausente: {key}")
entry = data.get("entry") or "dist/index.js"
if os.path.isabs(entry):
    raise SystemExit(f"entrada de plugin fora do dashboard: {entry}")
dashboard = os.path.realpath(os.path.join(base, "dashboard"))
dist = os.path.realpath(os.path.join(dashboard, entry))
if dist != dashboard and not dist.startswith(dashboard + os.sep):
    raise SystemExit(f"entrada de plugin fora do dashboard: {entry}")
if not os.path.isfile(dist):
    raise SystemExit(f"dist ausente: {dist}")
PY
    PLUGIN_DIRS="$PLUGIN_DIRS$d"$'\n'
  done
  [ -n "$PLUGIN_DIRS" ] || abort "plugins ausentes no kit: $base nao tem subdiretorios de plugin"
}

preconditions() {
  local require_head=$1
  check_tools
  [ -d "$INSTALL_DIR" ] || abort "install-dir nao existe: $INSTALL_DIR"
  [ -d "$HERMES_HOME_DIR" ] || abort "hermes-home nao existe: $HERMES_HOME_DIR"
  check_disk
  validate_kit_themes
  validate_kit_plugins

  if [ -n "$DIST_SRC" ]; then
    [ -d "$DIST_SRC" ] || abort "--dist-src nao existe: $DIST_SRC"
    [ -f "$DIST_SRC/index.html" ] || abort "--dist-src sem index.html: $DIST_SRC/index.html"
    [ -d "$DIST_SRC/assets" ] || abort "--dist-src sem assets/: $DIST_SRC/assets"
  else
    command -v node >/dev/null 2>&1 || abort "node ausente no PATH (build do painel)"
    [ -f "$INSTALL_DIR/$WEB_BUILD_FILE" ] || abort "build ausente: $INSTALL_DIR/$WEB_BUILD_FILE"
    [ -d "$INSTALL_DIR/web/node_modules" ] || abort "web/node_modules ausente em $INSTALL_DIR"
    [ -f "$INSTALL_DIR/web/public/favicon.ico" ] || abort "favicon ausente: $INSTALL_DIR/web/public/favicon.ico"
  fi

  [ -d "$INSTALL_DIR/.git" ] || abort "install-dir nao e um clone git: $INSTALL_DIR"
  if [ "$require_head" -eq 1 ]; then
    [[ "$EXPECT_HEAD" =~ ^[0-9a-f]{40}$ ]] \
      || abort "--expect-head obrigatorio ao aplicar e deve ter 40 hex minusculos (veio: ${EXPECT_HEAD:-<vazio>})"
    local head
    head=$(git -C "$INSTALL_DIR" rev-parse HEAD 2>/dev/null || true)
    [ -n "$head" ] || abort "git rev-parse HEAD falhou em $INSTALL_DIR"
    [ "$head" = "$EXPECT_HEAD" ] \
      || abort "drift do checkout: HEAD=$head != --expect-head=$EXPECT_HEAD (bloqueio, nao aviso)"
  fi
}

print_plan() {
  local bkp=$BACKUP_DIR
  log "PLANO DE PAINEL DEPLOY"
  log "  alvo:          $ALVO"
  log "  install-dir:   $INSTALL_DIR"
  log "  hermes-home:   $HERMES_HOME_DIR"
  log "  porta:         $PORT"
  log "  versao:        $VERSAO"
  log "  kit-dir:       $KIT_DIR"
  log "  backup:        $bkp"
  log "  expect-head:   ${EXPECT_HEAD:-<nao informado>}"
  log "  tema ativo:    $TEMA_ATIVO (somente leitura)"
  if [ -n "$DIST_SRC" ]; then
    log "  web_dist:      copiar $DIST_SRC -> hermes_cli/web_dist"
  else
    log "  web_dist:      node $WEB_BUILD_FILE (HERMES_WEB_BUILD_LIGHT=1) em $INSTALL_DIR"
  fi
  log "  temas:         beebot.yaml + beebot-escuro.yaml"
  if [ "$SEM_PLUGINS" -eq 1 ]; then
    log "  plugins:       nenhum (--sem-plugins)"
  elif [ -n "$PLUGIN_DIRS" ]; then
    local d
    while IFS= read -r d; do
      [ -n "$d" ] || continue
      log "  plugin:        $(basename "$d")"
    done <<<"$PLUGIN_DIRS"
  else
    log "  plugins:       (validados nas pre-condicoes)"
  fi
}

emit_json() {
  RUNBOOK_ALVO="$ALVO" RUNBOOK_VERDICT="${1:-ok}" RUNBOOK_DRY="$([ "$DRY_RUN" -eq 1 ] && echo true || echo false)" \
  RUNBOOK_VERSAO="$VERSAO" RUNBOOK_BKP="$BACKUP_DIR" RUNBOOK_BUILD="$WEB_BUILD_STATUS" \
  RUNBOOK_ANTES="$WEB_ANTES" RUNBOOK_DEPOIS="$WEB_DEPOIS" \
  RUNBOOK_TEMA_BEEBOT="${TEMA_RESULT_BEEBOT:-}" RUNBOOK_TEMA_ESCURO="${TEMA_RESULT_ESCURO:-}" \
  RUNBOOK_INSTALADOS="$PLUGINS_INSTALADOS" RUNBOOK_IGUAIS="$PLUGINS_IGUAIS" \
  RUNBOOK_MOTIVO="$([ "$SEM_PLUGINS" -eq 1 ] && echo '--sem-plugins declarado' || echo '')" \
  RUNBOOK_TEMA_ATIVO="${ACTIVE_MEASURED:-$TEMA_ATIVO}" \
  RUNBOOK_SMOKE_THEMES="${SMOKE_THEMES:-}" RUNBOOK_SMOKE_PLUGINS="${SMOKE_PLUGINS:-}" RUNBOOK_SMOKE_INDEX="${SMOKE_INDEX:-}" \
  RUNBOOK_DETALHES="$DETALHES" \
  python3 - <<'PY'
import json
import os


def env(name):
    return os.environ.get(name, "")


def lines(name):
    raw = env(name)
    return [x for x in raw.split("\n") if x]


data = {
    "runbook": "painel-deploy",
    "alvo": env("RUNBOOK_ALVO"),
    "verdict": env("RUNBOOK_VERDICT"),
    "dry_run": env("RUNBOOK_DRY") == "true",
    "versao": env("RUNBOOK_VERSAO"),
    "bkp": env("RUNBOOK_BKP"),
    "web_dist": {
        "build": env("RUNBOOK_BUILD"),
        "antes": env("RUNBOOK_ANTES"),
        "depois": env("RUNBOOK_DEPOIS"),
    },
    "temas": {
        "beebot": env("RUNBOOK_TEMA_BEEBOT"),
        "beebot-escuro": env("RUNBOOK_TEMA_ESCURO"),
    },
    "plugins": {
        "instalados": lines("RUNBOOK_INSTALADOS"),
        "iguais": lines("RUNBOOK_IGUAIS"),
        "motivo": env("RUNBOOK_MOTIVO"),
    },
    "tema_ativo": env("RUNBOOK_TEMA_ATIVO"),
    "smoke": {
        "themes": int(env("RUNBOOK_SMOKE_THEMES") or 0),
        "plugins": int(env("RUNBOOK_SMOKE_PLUGINS") or 0),
        "index": int(env("RUNBOOK_SMOKE_INDEX") or 0),
    },
    "detalhes": lines("RUNBOOK_DETALHES"),
}
print(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
PY
}

norm_sha() {
  # sha256 do arquivo com CRLF normalizado para LF (HTML servido pode vir com CRLF).
  python3 - "$1" <<'PY'
import hashlib
import sys
with open(sys.argv[1], "rb") as fh:
    data = fh.read().replace(b"\r\n", b"\n")
print(hashlib.sha256(data).hexdigest())
PY
}

mark_detail() {
  DETALHES="${DETALHES}$1"$'\n'
}

do_smoke() {
  local quiet=${1:-0}
  local tmp base code asset asset_code
  [ -d "$INSTALL_DIR" ] || { printf 'SMOKE FAIL: install-dir ausente %s\n' "$INSTALL_DIR" >&2; exit 3; }
  command -v curl >/dev/null 2>&1 || { printf 'SMOKE FAIL: curl ausente\n' >&2; exit 3; }
  tmp=$(mktemp -d) || { printf 'SMOKE FAIL: mktemp falhou\n' >&2; exit 3; }
  base="http://127.0.0.1:$PORT"

  code=$(curl -sS -o "$tmp/themes.json" -w '%{http_code}' "$base/api/dashboard/themes" 2>"$tmp/err") \
    || { rm -rf "$tmp"; printf 'SMOKE FAIL: GET /api/dashboard/themes falhou: %s\n' "$(cat "$tmp/err" 2>/dev/null)" >&2; exit 3; }
  [ "$code" = "200" ] || { rm -rf "$tmp"; printf 'SMOKE FAIL: /api/dashboard/themes devolveu %s\n' "$code" >&2; exit 3; }
  if ! ACTIVE_MEASURED=$(python3 - "$tmp/themes.json" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as fh:
    data = json.load(fh)
active = data.get("active")
if not isinstance(active, str):
    sys.exit("themes sem campo active")
print(active)
PY
  ); then
    rm -rf "$tmp"
    printf 'SMOKE FAIL: /api/dashboard/themes sem JSON valido/active\n' >&2
    exit 3
  fi
  [ "$ACTIVE_MEASURED" = "$TEMA_ATIVO" ] || { rm -rf "$tmp"; printf 'SMOKE FAIL: tema ativo %s != esperado %s\n' "$ACTIVE_MEASURED" "$TEMA_ATIVO" >&2; exit 3; }
  SMOKE_THEMES=$code
  [ "$quiet" -eq 1 ] || log "smoke themes: 200 active=$ACTIVE_MEASURED"

  code=$(curl -sS -o "$tmp/plugins.json" -w '%{http_code}' "$base/api/dashboard/plugins" 2>"$tmp/err") \
    || { rm -rf "$tmp"; printf 'SMOKE FAIL: GET /api/dashboard/plugins falhou\n' >&2; exit 3; }
  [ "$code" = "200" ] || { rm -rf "$tmp"; printf 'SMOKE FAIL: /api/dashboard/plugins devolveu %s\n' "$code" >&2; exit 3; }
  python3 - "$tmp/plugins.json" <<'PY' || { rm -rf "$tmp"; printf 'SMOKE FAIL: /api/dashboard/plugins nao e JSON valido\n' >&2; exit 3; }
import json
import sys
with open(sys.argv[1], encoding="utf-8") as fh:
    json.load(fh)
PY
  SMOKE_PLUGINS=$code
  [ "$quiet" -eq 1 ] || log "smoke plugins: 200"

  code=$(curl -sS -o "$tmp/index.html" -w '%{http_code}' "$base/" 2>"$tmp/err") \
    || { rm -rf "$tmp"; printf 'SMOKE FAIL: GET / falhou\n' >&2; exit 3; }
  [ "$code" = "200" ] || { rm -rf "$tmp"; printf 'SMOKE FAIL: GET / devolveu %s\n' "$code" >&2; exit 3; }
  asset=$(grep -o '/assets/index-[A-Za-z0-9_.-]*\.js' "$tmp/index.html" | head -1 || true)
  [ -n "$asset" ] || { rm -rf "$tmp"; printf 'SMOKE FAIL: index sem /assets/index-*.js\n' >&2; exit 3; }
  asset_code=$(curl -sS -o /dev/null -w '%{http_code}' "$base$asset" 2>"$tmp/err") \
    || { rm -rf "$tmp"; printf 'SMOKE FAIL: GET %s falhou\n' "$asset" >&2; exit 3; }
  [ "$asset_code" = "200" ] || { rm -rf "$tmp"; printf 'SMOKE FAIL: asset %s devolveu %s\n' "$asset" "$asset_code" >&2; exit 3; }
  SMOKE_INDEX=$code
  [ "$quiet" -eq 1 ] || log "smoke index: 200 asset=$asset"

  local local_index=$INSTALL_DIR/hermes_cli/web_dist/index.html
  [ -f "$local_index" ] || { rm -rf "$tmp"; printf 'SMOKE FAIL: web_dist/index.html ausente em %s\n' "$INSTALL_DIR/hermes_cli/web_dist" >&2; exit 3; }
  local served_sha local_sha
  served_sha=$(norm_sha "$tmp/index.html")
  local_sha=$(norm_sha "$local_index")
  [ "$served_sha" = "$local_sha" ] || { rm -rf "$tmp"; printf 'SMOKE FAIL: index servido (%s) != web_dist local (%s)\n' "${served_sha:0:8}" "${local_sha:0:8}" >&2; exit 3; }
  [ "$quiet" -eq 1 ] || log "smoke index bytes: local == servido (${local_sha:0:8})"

  rm -rf "$tmp"
  if [ "$quiet" -eq 0 ]; then
    log "SMOKE OK"
    printf 'SMOKE OK\n'
  fi
}

# ---------------------------------------------------------------------------
# Backup verificado
# ---------------------------------------------------------------------------

backup_one_tar() {
  local out=$1 src=$2 entry=$3 absent_marker=$4
  if [ -d "$src/$entry" ]; then
    tar -czf "$BACKUP_DIR/$out" -C "$src" "$entry" 2>/dev/null \
      || fail "tar de $entry falhou ($BACKUP_DIR/$out)"
  else
    printf 'AUSENTE\n' >"$BACKUP_DIR/$absent_marker" || fail "nao gravei $absent_marker"
  fi
}

verify_tar() {
  local file=$1 entry=$2 list top
  [ -f "$file" ] || return 0
  list=$(tar -tzf "$file" 2>/dev/null) || fail "tar -tzf falhou em $file"
  [ -n "$list" ] || fail "tar vazio: $file"
  top=${list%%$'\n'*}
  case $top in
    "$entry"|"$entry"/*) : ;;
    *) fail "tar $file com entrada de topo inesperada: $top (esperado $entry)" ;;
  esac
}

write_meta() {
  local idx_sha web_present themes_present plugins_present host ts
  local webdist=$INSTALL_DIR/hermes_cli/web_dist
  if [ -f "$webdist/index.html" ]; then idx_sha=$(sha256_file "$webdist/index.html"); web_present=true; else idx_sha=""; web_present=false; fi
  [ -d "$HERMES_HOME_DIR/dashboard-themes" ] && themes_present=true || themes_present=false
  [ -d "$HERMES_HOME_DIR/plugins" ] && plugins_present=true || plugins_present=false
  host=$(hostname 2>/dev/null || printf 'unknown')
  ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  RUNBOOK_ALVO="$ALVO" RUNBOOK_VERSAO="$VERSAO" RUNBOOK_EXPECT="$EXPECT_HEAD" \
  RUNBOOK_INSTALL="$INSTALL_DIR" RUNBOOK_HOME="$HERMES_HOME_DIR" RUNBOOK_PORT="$PORT" \
  RUNBOOK_KIT="$KIT_DIR" RUNBOOK_TEMA="$TEMA_ATIVO" RUNBOOK_TS="$ts" RUNBOOK_HOST="$host" \
  RUNBOOK_IDX="$idx_sha" RUNBOOK_WEB_PRESENT="$web_present" \
  RUNBOOK_THEMES_PRESENT="$themes_present" RUNBOOK_PLUGINS_PRESENT="$plugins_present" \
  python3 - "$BACKUP_DIR/META.json" <<'PY' || fail "nao gravei META.json"
import json
import os
import sys

data = {
    "alvo": os.environ["RUNBOOK_ALVO"],
    "versao": os.environ["RUNBOOK_VERSAO"],
    "expect_head": os.environ["RUNBOOK_EXPECT"],
    "install_dir": os.environ["RUNBOOK_INSTALL"],
    "hermes_home": os.environ["RUNBOOK_HOME"],
    "port": int(os.environ["RUNBOOK_PORT"]),
    "kit_dir": os.environ["RUNBOOK_KIT"],
    "tema_ativo": os.environ["RUNBOOK_TEMA"],
    "ts": os.environ["RUNBOOK_TS"],
    "hostname": os.environ["RUNBOOK_HOST"],
    "web_dist_index_sha256": os.environ["RUNBOOK_IDX"],
    "web_dist_present": os.environ["RUNBOOK_WEB_PRESENT"] == "true",
    "themes_present": os.environ["RUNBOOK_THEMES_PRESENT"] == "true",
    "plugins_present": os.environ["RUNBOOK_PLUGINS_PRESENT"] == "true",
}
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=True)
    fh.write("\n")
PY
}

do_backup() {
  log "backup: $BACKUP_DIR"
  mkdir -p "$BACKUP_DIR" || fail "nao criei $BACKUP_DIR"
  backup_one_tar web_dist.tar.gz "$INSTALL_DIR/hermes_cli" web_dist AUSENTE-web_dist.txt
  backup_one_tar dashboard-themes.tar.gz "$HERMES_HOME_DIR" dashboard-themes AUSENTE-dashboard-themes.txt
  backup_one_tar plugins.tar.gz "$HERMES_HOME_DIR" plugins AUSENTE-plugins.txt

  ( cd "$BACKUP_DIR" && sha256sum ./*.tar.gz >SHA256SUMS ) 2>/dev/null || true
  if [ -f "$BACKUP_DIR/SHA256SUMS" ]; then
    ( cd "$BACKUP_DIR" && sha256sum -c SHA256SUMS >/dev/null 2>&1 ) \
      || fail "SHA256SUMS do backup nao confere (nada escrito no install-dir/hermes-home)"
  fi
  verify_tar "$BACKUP_DIR/web_dist.tar.gz" web_dist
  verify_tar "$BACKUP_DIR/dashboard-themes.tar.gz" dashboard-themes
  verify_tar "$BACKUP_DIR/plugins.tar.gz" plugins

  write_meta

  mkdir -p "$HERMES_HOME_DIR/backups/painel" || fail "nao criei $HERMES_HOME_DIR/backups/painel"
  printf '%s\n' "$BACKUP_DIR" >"$HERMES_HOME_DIR/backups/painel/ULTIMO" \
    || fail "nao gravei ULTIMO"
  log "backup verificado: ULTIMO -> $BACKUP_DIR"
}

# ---------------------------------------------------------------------------
# web_dist
# ---------------------------------------------------------------------------

apply_web_build() {
  local webdist=$INSTALL_DIR/hermes_cli/web_dist idx
  if [ -f "$webdist/index.html" ]; then WEB_ANTES=$(sha8 "$webdist/index.html"); fi
  WEB_BUILD_STATUS=sim
  log "build: node $WEB_BUILD_FILE (HERMES_WEB_BUILD_LIGHT=1)"
  if ( cd "$INSTALL_DIR" && HERMES_WEB_BUILD_LIGHT=1 node "$WEB_BUILD_FILE" ); then
    :
  else
    fail "build do painel falhou (backup em $BACKUP_DIR; rode o rollback)"
  fi
  idx=$webdist/index.html
  [ -f "$idx" ] || fail "build nao produziu $idx"
  WEB_DEPOIS=$(sha8 "$idx")
  log "build ok: antes=${WEB_ANTES:-<vazio>} depois=$WEB_DEPOIS"
}

apply_web_dist_src() {
  local webdist=$INSTALL_DIR/hermes_cli/web_dist new evidence src_sha
  WEB_BUILD_STATUS=nao
  if [ -f "$webdist/index.html" ]; then WEB_ANTES=$(sha8 "$webdist/index.html"); fi
  new=$INSTALL_DIR/hermes_cli/web_dist.novo.$$
  evidence=$BACKUP_DIR/web_dist.substituido
  src_sha=$(sha8 "$DIST_SRC/index.html")
  (
    set -e
    rm -rf "$new"
    mkdir -p "$new"
    cp -a "$DIST_SRC/." "$new/"
    [ -f "$new/index.html" ] || { echo "dist-src sem index.html" >&2; exit 1; }
    if [ -d "$webdist" ]; then
      rm -rf "$evidence"
      mv "$webdist" "$evidence"
    fi
    mv "$new" "$webdist"
  ) || fail "swap de web_dist (--dist-src) falhou"
  [ -f "$webdist/index.html" ] || fail "web_dist sem index.html apos swap"
  WEB_DEPOIS=$(sha8 "$webdist/index.html")
  log "copy ok: antes=${WEB_ANTES:-<vazio>} depois=$WEB_DEPOIS (src=$src_sha)"
}

# ---------------------------------------------------------------------------
# Temas
# ---------------------------------------------------------------------------

install_theme() {
  local name=$1 src dst tmp
  src=$KIT_DIR/kit/dashboard-themes/$name
  dst=$HERMES_HOME_DIR/dashboard-themes/$name
  mkdir -p "$HERMES_HOME_DIR/dashboard-themes" || fail "nao criei dashboard-themes"
  if [ -f "$dst" ] && [ "$(sha256_file "$src")" = "$(sha256_file "$dst")" ]; then
    printf '%s' igual
    return 0
  fi
  tmp=$dst.tmp.$$
  cp -f "$src" "$tmp" || { rm -f "$tmp"; fail "nao copiei tema $name"; }
  chmod 0644 "$tmp" || true
  mv -f "$tmp" "$dst" || { rm -f "$tmp"; fail "nao movi tema $name"; }
  printf '%s' instalado
}

# ---------------------------------------------------------------------------
# Plugins
# ---------------------------------------------------------------------------

signature_of_dir() {
  python3 - "$1" <<'PY'
import hashlib
import os
import sys

root = sys.argv[1]
entries = []
for base, dirs, files in os.walk(root):
    dirs.sort()
    for name in sorted(files):
        path = os.path.join(base, name)
        rel = os.path.relpath(path, root)
        with open(path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        entries.append(f"{rel}:{digest}")
print(hashlib.sha256("\n".join(entries).encode()).hexdigest())
PY
}

install_plugin() {
  local srcdir=$1 name dst tmp sig_src sig_dst
  name=$(basename "$srcdir")
  dst=$HERMES_HOME_DIR/plugins/$name
  if [ -d "$dst" ]; then
    sig_src=$(signature_of_dir "$srcdir")
    sig_dst=$(signature_of_dir "$dst")
    if [ -n "$sig_src" ] && [ "$sig_src" = "$sig_dst" ]; then
      PLUGINS_IGUAIS="${PLUGINS_IGUAIS}$name"$'\n'
      log "plugin $name: igual"
      return 0
    fi
  fi
  tmp=$HERMES_HOME_DIR/plugins/.$name.tmp.$$
  mkdir -p "$HERMES_HOME_DIR/plugins" || fail "nao criei plugins/"
  rm -rf "$tmp"
  cp -a "$srcdir" "$tmp" || { rm -rf "$tmp"; fail "nao copiei plugin $name"; }
  rm -rf "$dst"
  mv "$tmp" "$dst" || { rm -rf "$tmp"; fail "nao movi plugin $name"; }
  PLUGINS_INSTALADOS="${PLUGINS_INSTALADOS}$name"$'\n'
  log "plugin $name: instalado"
}

write_plugins_installed() {
  [ -n "$PLUGINS_INSTALADOS" ] || return 0
  printf '%s' "$PLUGINS_INSTALADOS" >"$BACKUP_DIR/plugins-instalados.txt" \
    || fail "nao gravei plugins-instalados.txt"
}

rescan_plugins() {
  local code
  code=$(curl -sS -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/dashboard/plugins/rescan" 2>/dev/null || true)
  if [ "$code" = "200" ]; then
    log "rescan de plugins: 200"
  else
    log "rescan de plugins: ${code:-erro} (nao falha o deploy)"
    mark_detail "rescan de plugins devolveu ${code:-erro}"
  fi
}

# ---------------------------------------------------------------------------
# Aplicacao
# ---------------------------------------------------------------------------

TEMA_RESULT_BEEBOT=""
TEMA_RESULT_ESCURO=""

do_apply() {
  local require_head=1
  [ "$DRY_RUN" -eq 1 ] && require_head=0
  resolve_versao
  preconditions "$require_head"

  if [ "$DRY_RUN" -eq 1 ]; then
    print_plan
    log "DRY-RUN: nada foi mutado"
    emit_json ok
    exit 0
  fi

  do_backup

  if [ -n "$DIST_SRC" ]; then
    apply_web_dist_src
  else
    apply_web_build
  fi

  TEMA_RESULT_BEEBOT=$(install_theme beebot.yaml)
  TEMA_RESULT_ESCURO=$(install_theme beebot-escuro.yaml)
  log "temas: beebot=$TEMA_RESULT_BEEBOT beebot-escuro=$TEMA_RESULT_ESCURO"

  local d
  if [ "$SEM_PLUGINS" -eq 1 ]; then
    log "plugins: nenhum (--sem-plugins)"
  elif [ -n "$PLUGIN_DIRS" ]; then
    while IFS= read -r d; do
      [ -n "$d" ] || continue
      install_plugin "$d"
    done <<<"$PLUGIN_DIRS"
  fi
  write_plugins_installed

  rescan_plugins

  do_smoke 1
  log "smoke embutido: ok"
  emit_json ok
}

if [ "$SMOKE_MODE" -eq 1 ]; then
  resolve_versao
  do_smoke 0
  exit 0
fi

do_apply