# BEEBOTFRAME1 — iframe de mesma origem no painel web

## Mudança

Diretiva `frame-ancestors` da política do painel web (só emitida quando
`request.app.state.ui_surface == "webapp"`):

- **Antes:** `hermes_cli/webapp_page_policy.py:56` — `"frame-ancestors 'none'",`
- **Depois:** `hermes_cli/webapp_page_policy.py:58` — `"frame-ancestors 'self'",`

Foi acrescentado um comentário de duas linhas (linhas 56–57) acima da diretiva.

## Motivo

O bee.ide embute o Desktop web em iframe de **mesma origem**
(`https://bee.beesy.ia.br`). `'self'` libera exatamente a própria origem — nunca
lista de hosts, nunca `*`, nunca `https:`. Mesma origem é o limite aceito.

## O que NÃO mudou

Nenhuma outra diretiva da política foi tocada:

`default-src`, `script-src`, `script-src-attr`, `style-src`, `font-src`,
`connect-src`, `img-src`, `media-src`, `worker-src`, `frame-src`,
`manifest-src`, `object-src`, `base-uri`, `form-action`.
`X-Content-Type-Options: nosniff` continua igual; **nenhum `X-Frame-Options`**
foi adicionado. O escopo continua restrito a `ui_surface == "webapp"` (o Desktop
nativo não é servido por aqui).

## Todas as ocorrências de `frame-ancestors` no repo

| arquivo:linha | valor | situação |
|---|---|---|
| `hermes_cli/webapp_page_policy.py:58` | `'self'` | **alterado** (política do painel web) |
| `tests/hermes_cli/test_webapp_page_csp.py:66` | `'self'` | **alterado** (teste da política acima) |
| `hermes_cli/webapp_previews.py:16` | `'self'` | já era `'self'` (previews) |
| `tests/hermes_cli/test_webapp_preview_documents.py:24,63` | `'self'` | já afirmam `'self'` (previews) |
| `hermes_cli/web_routers/webapp.py:333` | `'none'` | página de handoff/launch (não é o documento do painel); fora do escopo fechado |
| `gateway/platforms/api_server.py:631` | `'none'` | API server do gateway, superfície distinta (também manda `X-Frame-Options: DENY`); fora do escopo |
| `tests/gateway/test_api_server.py:770` | `'none'` | teste do API server acima; fora do escopo |
| `hermes_cli/session_export_html.py:26` | `'none'` | HTML exportado de sessão, documento autônomo; fora do escopo |
| `optional-skills/security/web-pentest/references/exploitation-techniques.md:183` | — | referência de skill, não emite header |

Só a página do painel (`ui_surface == "webapp"`) é emoldurada pelo bee.ide; as
demais superfícies têm semânticas próprias e ficaram intocadas para não ampliar
o escopo (brief, "Escopo fechado").

## Provas

### Teste específico do arquivo mudado

```
$ HERMES_PYTHON=/srv/bee-data/dev/o2-home/hermes-run/.hermes/installs/2dbd8b704eb07675/test-environment/gen-ea143dc352f040278c5744e4277546eb/venv/bin/python \
    scripts/run_tests.sh tests/hermes_cli/test_webapp_page_csp.py
...
[100.0% | 3/~3 | ✓9 | ✗0] ✓ tests/hermes_cli/test_webapp_page_csp.py (9✓ 1s, 4.3s)
=== Summary: 1 files, 9 tests passed, 0 failed, 1 skipped (100% complete) in 4.4s (16 workers) ===
EXIT=0
```

### Header gerado (request fake com `ui_surface = "webapp"`)

```
$ python - <<'PY'   # imports page_headers, fake request, prints CSP
from types import SimpleNamespace
from starlette.requests import Request
from hermes_cli.webapp_page_policy import page_headers

scope = {"type": "http", "app": SimpleNamespace(state=SimpleNamespace(ui_surface="webapp")), "headers": []}
headers = page_headers(Request(scope), "<html><body></body></html>", {})
print(headers["Content-Security-Policy"])
assert "frame-ancestors 'self'" in headers["Content-Security-Policy"]
assert "frame-ancestors 'none'" not in headers["Content-Security-Policy"]
assert "X-Frame-Options" not in headers
PY
default-src 'none'; script-src 'self' blob: 'wasm-unsafe-eval' ; script-src-attr 'none'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' data: https://fonts.gstatic.com; connect-src * ws: wss: data: blob:; img-src 'self' data: blob: https: http:; media-src * data: blob:; worker-src 'self' blob:; frame-src 'self' blob: data: https: http:; manifest-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'
EXIT=0
```

A saída mostra `frame-ancestors 'self'` e nenhuma origem externa na diretiva.

### Commit da mudança

```
$ git show --stat HEAD
commit cb9c96e948dbd91c110ed008e99f2c169683e3a5
...
 hermes_cli/webapp_page_policy.py         | 4 +++-
 tests/hermes_cli/test_webapp_page_csp.py | 3 ++-
 2 files changed, 5 insertions(+), 2 deletions(-)
```

SHA do commit da mudança: `cb9c96e948dbd91c110ed008e99f2c169683e3a5`.
