#!/usr/bin/env bash
# Instala o pacote do painel bee.bot sobre uma arvore do app (dist-webapp).
# Uso: painel-bee.sh install <pacote.tar.gz> <app_dir>
#      painel-bee.sh rollback <app_dir>
#      painel-bee.sh status <app_dir>
# app_dir = pasta que contem apps/desktop/dist-webapp (ex.: /home/dev/.hermes/hermes-agent)
set -euo pipefail

usage() {
  echo "uso: $0 install <pacote.tar.gz> <app_dir> | rollback <app_dir> | status <app_dir>" >&2
  exit 1
}

case "${1:-}" in
  install)
    PKG="${2:?pacote}"; APP="${3:?app_dir}"
    DIST="$APP/apps/desktop/dist-webapp"; BK="$APP/.painel-bee-backup"; MAN="$APP/.painel-bee-manifest"
    [ -f "$PKG" ] || { echo "ERRO: pacote nao existe: $PKG" >&2; exit 2; }
    [ -f "$PKG.sha256" ] || { echo "ERRO: arquivo sha256 nao existe: $PKG.sha256" >&2; exit 2; }
    WANT="$(awk '{print $1}' "$PKG.sha256")"
    [ -n "$WANT" ] || { echo "ERRO: sha256 vazio em $PKG.sha256" >&2; exit 2; }
    GOT="$(sha256sum "$PKG" | awk '{print $1}')"
    if [ "$WANT" != "$GOT" ]; then
      echo "ERRO: sha256 nao confere (esperado $WANT, obtido $GOT)" >&2; exit 2
    fi
    echo "sha256 ok: $GOT"
    test -d "$DIST" || { echo "ERRO: $DIST nao existe (app_dir errado?)" >&2; exit 2; }
    TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
    tar -xzf "$PKG" -C "$TMP"
    if [ -f "$TMP/apps/desktop/dist-webapp/index.html" ]; then
      INNER="$TMP/apps/desktop/dist-webapp"
    elif [ -f "$TMP/index.html" ]; then
      INNER="$TMP"
    else
      echo "ERRO: pacote sem index.html (nem em apps/desktop/dist-webapp/ nem na raiz)" >&2; exit 3
    fi
    [ -e "$BK" ] || cp -a "$DIST" "$BK"
    rm -rf "$DIST"; mkdir -p "$DIST"; cp -a "$INNER"/. "$DIST"/
    { echo "pacote=$PKG"; echo "sha256=$GOT"; echo "instalado_em=$(date -Is)"; echo "backup=$BK"; } > "$MAN"
    echo "instalado; backup da tela anterior em $BK"
    ;;
  rollback)
    APP="${2:?app_dir}"
    DIST="$APP/apps/desktop/dist-webapp"; BK="$APP/.painel-bee-backup"; MAN="$APP/.painel-bee-manifest"
    [ -d "$BK" ] || { echo "ERRO: sem backup em $BK" >&2; exit 2; }
    rm -rf "$DIST"; cp -a "$BK" "$DIST"; rm -rf "$BK" "$MAN"
    echo "voltou para a tela anterior ($DIST)"
    ;;
  status)
    APP="${2:?app_dir}"
    MAN="$APP/.painel-bee-manifest"
    if [ -f "$MAN" ]; then echo "instalado:"; cat "$MAN"; else echo "sem manifest (tela de fabrica)"; fi
    ;;
  *) usage;;
esac
