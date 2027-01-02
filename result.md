# P112PAINEL — port de 4 correções para `front/P112PAINEL`

Base: `front/v1.1.2` @ `7bb5d2011a77c1c8ee61693f319f2cc5c5e56013`.
Origem: `release/v0.23.5.1` (commits `863dfda6c0`, `ed7de21a23`, `5b7cf6d8ef`, `c0e0669ef0`).
Todas as correções provadas vermelho→verde com `scripts/run_tests.sh`, horários em UTC.

## Resumo

| # | Correção | Origem | Commit | Teste |
|---|----------|--------|--------|-------|
| 1 | CSP `frame-ancestors 'self'` na página do painel | `863dfda6c0` | `36d67a94af` | `tests/hermes_cli/test_webapp_page_csp.py` |
| 2 | Perfil dev/admin no menu + gate de configuração no servidor | `ed7de21a23` | `d41aa71f99`, `d5232e29fc` | `tests/hermes_cli/test_web_perfil_menu.py` |
| 3 | Bloquear update embutido com bundle empacotado | `5b7cf6d8ef` | `d61e0c1aab` | `tests/hermes_cli/test_dashboard_admin_endpoints.py`, `tests/hermes_cli/test_web_server.py` |
| 4 | Cota upstream via relay custom encerra o turno sem fallback | `c0e0669ef0` | `178fd9d500` | `tests/agent/test_custom_provider_upstream_quota.py` |

## #1 — CSP `frame-ancestors 'self'`

- Arquivos: `hermes_cli/webapp_page_policy.py`, `tests/hermes_cli/test_webapp_page_csp.py`.
- Vermelho: `8 failed, 8 passed, 1 skipped` — Sat Jan 2 09:09:36 UTC 2027.
- Verde: `16 passed, 0 failed, 1 skipped` — Sat Jan 2 09:09:56 UTC 2027.

## #2 — Perfil dev/admin + gate no servidor

- Arquivos: `hermes_cli/web_server_perfil.py` (novo), `hermes_cli/config_defaults.py`
  (`dashboard.perfil_menu: "admin"`), `hermes_cli/web_routers/status.py`
  (`late("perfil_menu", ...)` + `dashboard.perfil_menu`), `hermes_cli/web_server.py`
  (`PerfilGateMiddleware`), `tests/hermes_cli/test_web_perfil_menu.py` (novo).
- Escopo: gate **servidor** apenas. Menu de UI em `web/` e docs em `website/` ficam para o card
  correspondente (fora deste run).
- Vermelho: `16 failed, 2 passed` — Sat Jan 2 09:10:55 UTC 2027.
- Verde: `18 passed, 0 failed` — Sat Jan 2 09:11:34 UTC 2027.
- Regressão colateral encontrada nos vizinhos: `perfil_menu()` chamava `load_config()` no hot
  path, que vincula o escopo raiz e criava `$HOME/.hermes` a cada request — visível no listing de
  `/api/files`. Corrigido em `d5232e29fc` trocando por `load_user_config_effective(backup=False)`
  (leitura sensível a presença, sem bind de escopo). `test_web_server_files.py`: `58 passed,
  0 failed, 2 skipped` — Sat Jan 2 09:46:58 UTC 2027.

## #3 — Update embutido com bundle empacotado

- Arquivos: `hermes_cli/web_server_files.py` (`dashboard_serves_packaged_webapp()` +
  wire em `_dashboard_local_update_managed_externally()`), `hermes_cli/web_routers/actions.py`
  (`_PACKAGED_WEBAPP_UPDATE_MESSAGE`, branch em `update_hermes` com código
  `dashboard_update_managed_by_package`, `install_method: managed-runtime` no check),
  `tests/hermes_cli/test_dashboard_admin_endpoints.py`, `tests/hermes_cli/test_web_server.py`.
- Vermelho: `test_dashboard_admin_endpoints.py` `1 failed` — Sat Jan 2 09:12:14 UTC 2027;
  `test_web_server.py` `1 failed` — Sat Jan 2 09:17:23 UTC 2027.
- Verde: `test_web_server.py` `7 passed` — Sat Jan 2 09:18:51 UTC 2027; ambos os arquivos
  `63 passed, 0 failed, 1 skipped` — Sat Jan 2 09:19:09 UTC 2027.

## #4 — Cota upstream via relay custom

- Arquivos: `hermes_cli/config_defaults.py` (`provider_error_policy.upstream_quota_stops_fallback:
  false`), `plugins/model-providers/custom/__init__.py` (`_upstream_quota_stops_fallback`,
  `_upstream_quota_reset_at`, `_upstream_quota_signature`, `_classify_relay_error`,
  `classify_api_error=_classify_relay_error`), `tests/agent/test_custom_provider_upstream_quota.py`
  (novo). Port inteiro do fonte.
- Vermelho: `4 failed, 11 passed` — Sat Jan 2 09:25:50 UTC 2027.
- Verde: `15 passed, 0 failed` — Sat Jan 2 09:27:31 UTC 2027.

## Suites vizinhas

`scripts/run_tests.sh tests/hermes_cli/test_web*.py -q` (174 arquivos):

- Resultado: `2233 passed, 6 failed, 31 skipped` em 1014.3s — Sat Jan 2 09:49:50 UTC 2027
  (fim ~10:06 UTC).
- As 6 falhas são todas `test_web_memory_provider_setup_install.py::
  test_setup_admits_real_provider_union_and_keeps_selection_on_failure[...]`
  (`AssertionError: real PM admission test requires uv`): o ambiente de teste limpo não tem `uv`
  no PATH. **Pré-existentes e ambientais**, não tocam o código alterado. Confirmado isoladamente.
- `tests/hermes_cli/test_kanban_parser*.py` não existe neste ramo → vizinho N/A.

## Observações

- Nenhum segredo em card/log/`result.md`.
- `release/v0.23.5.1`, `main`, `master` intocados; sem merge/rebase/pull; sem push.
- `result.md` commitado no ramo do run.