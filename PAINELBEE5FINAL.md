# PAINELBEE5FINAL — consolidar os dois trabalhos e empacotar o painel bee.bot

## O que foi feito
- Cherry-pick de `a36ce2696e8e5b7a3e8f975408f7475bd23ff7e8` (`PAINELBEE4ONGOING`, painel "Em andamento"
  + rota `GET /ongoing`) por cima de `4d5b0304` (`PAINELBEE3MARCA`, rebrand bee.bot).
  Aplicou **sem conflito**; marca (bee.bot) e bloco `ongoing` coexistem nos arquivos compartilhados
  (`i18n.ts`, `api.ts`, `types.ts`, `plugin.tsx`, `board.tsx`). Nada foi descartado nem renomeado.
- Integração conferida lendo os arquivos (rota, pane, flags), provas rodadas, tela compilada e empacotada
  com sha256.

## Tabela item a item

| Item | Realização (arquivo:linha) |
|---|---|
| Marca bee.bot | `apps/desktop/src/store/browser-tab-title.ts:31` (`APP_NAME = 'bee.bot'`), `apps/desktop/src/store/profile.ts:60` (`DEFAULT_AGENT_DISPLAY_NAME = 'bee.bot'`), `apps/desktop/src/i18n/en.ts:93` (valores `bee.bot`), `<title>bee.bot</title>` em `apps/desktop/dist-webapp/index.html:17` |
| Vocabulário Bots | `apps/desktop/src/i18n/en.ts:347` (`bots: 'Bots'`), `apps/desktop/src/plugins/hermes-bots/roster-chrome-locales.ts:17` (`title: "Bots"`) |
| Telemetria off | `apps/desktop/src/store/shared-metrics.ts:91` (`SHARED_METRICS_OFFER_ENABLED = false`) |
| Layout novo desligado | `apps/shared/src/portal-shell-flag.ts:11` (`PORTAL_SHELL_RELEASE_ENABLED: boolean = false`) |
| Suítes > Repos > Bots | Bots: `apps/desktop/src/plugins/hermes-bots/bot-row.tsx:285` (`displayName(bot, meta)`); Repos: `apps/desktop/src/store/projects.ts:1153` (scan `GET /api/chat/workspaces?scan=1`); nav com rótulo de texto: `apps/desktop/src/app/chat/sidebar/simplified-global-nav.tsx:197` |
| Em andamento por bot | Rota: `plugins/kanban/dashboard/plugin_api.py:463` (`@router.get("/ongoing")` → `_collect_ongoing`); pane: `apps/desktop/src/plugins/kanban/plugin.tsx:36` (import `OngoingPane`), `:182` (`registerOngoingPane`, id `ongoing`, render `<OngoingPane />`), `:258` (registro no boot); UI: `apps/desktop/src/plugins/kanban/ongoing.tsx` |

## Provas

| Prova | Comando | Resultado |
|---|---|---|
| pytest ongoing | `scripts/run_tests.sh tests/plugins/test_kanban_ongoing_bot.py` | **5 passed** (0 failed) |
| typecheck desktop | `node scripts/typecheck.mjs` (em `apps/desktop`) | **exit 0** |
| vitest ongoing | `vitest run src/plugins/kanban/ongoing.test.tsx src/plugins/kanban/plugin-ongoing-pane.test.tsx` | **24 passed** (2 files) |
| build webapp | `node scripts/build-webapp.mjs` (em `apps/desktop`) | **exit 0**, gerou `apps/desktop/dist-webapp/index.html` |
| marca no build | `grep -c ">bee\.bot<" apps/desktop/dist-webapp/index.html` | **1** |

Ambiente: node 22.23.5 com `pnpm_config_engine_strict=false`; pnpm 12.15.0 (pin do `pm/lock.json`, via
`corepack prepare pnpm@12.15.0`), `pnpm install --frozen-lockfile`. Nenhum lock/`package.json` alterado.

## Pacote (entregável)

- Caminho: `/srv/bee-data/dev/tmp/PAINELBEE5FINAL/pkg/painel-bee-webapp-58297dbb0c2d.tar.gz`
- Tamanho: **22.692.835 bytes**
- sha256: `633b0b7dd0cae87c15f6e92d9bec259cc5945683b09084974f03b57c49a7b291`
  (também em `painel-bee-webapp-58297dbb0c2d.sha256`)
- Conteúdo confirmado (`tar tzf … | head`): `./index.html`, `./assets/…`, `ds-assets/`, `hermes-frames/` etc.

## HEAD final

- Código empacotado (estado do build): `58297dbb0c2daa955c76ce1a8322ab48745c4144` (`58297dbb0c2d`)
  - `4d5b0304` PAINELBEE3MARCA (base)
  - `58297dbb` PAINELBEE4ONGOING (cherry-pick)
- Commit deste relatório (doc-only, não altera o pacote): `0b4029a7` (`PAINELBEE5FINAL.md`)
