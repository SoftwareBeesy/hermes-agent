# PAINELBEE4ONGOING — painel "Em andamento" por bot (rota `/ongoing`)

Fecha o item que ficou PARTIAL no relatório PAINELBEE2. Portei da linha `release/v0.23.5.1`
(`rel` = `f18a1928bfaaa3f5a15003b58af55526653b2c3b`) para esta base (`4b46fde7`), adaptando
ao formato já existente desta árvore. Nada de dependência nova, nada renomeado, `.github/`
intocado, `config.yaml` do HOME real intocado.

## Tabela item a item

| Item | Situação | Observação |
|---|---|---|
| Rota `GET /ongoing` em `plugins/kanban/dashboard/plugin_api.py` | **Portado** | Adaptada aos helpers já existentes aqui (`_errors_to_500`, `_conn`, `_resolve_board`, `_task_dict`, `_placeholders`). Somente leitura; agrupa por `assignee` e por board; não escreve no `kanban.db`. |
| `_ongoing_bucket(status)` | **Portado** | running/review → `running`, blocked → `blocked`, resto → `queue`. |
| `_blocked_rank(block_kind)` | **Portado** | `needs_input`/`capability` primeiro, stall genérico depois, `dependency` por último. |
| `_collect_ongoing(assignee, board)` | **Portado** | Varre todos os boards ativos (`list_boards(include_archived=False)`), ou um só quando `board` é dado; ordena por urgência; devolve `now/assignee/boards/groups/counts`. |
| `@router.get("/ongoing")` (valida `assignee`) | **Portado** | `assignee` vazio → 400 `"assignee is required"`; erros inesperados → 500 `"ongoing failed: …"`. |
| `apps/desktop/src/plugins/kanban/ongoing.tsx` (354 linhas) | **Portado** | Painel somente-leitura sobre o bot focado; junta todos os boards, agrupa por urgência, degrada honesto em `-32601`/404 ("não consigo ver", nunca "nada em andamento"). |
| `buildBotOngoing` / `blockedAgeLabel` / `ongoingTone` / `needsYou` | **Portado** | Lógica pura, coberta pelos testes. |
| Registro `OngoingPane` + `OngoingTabTitle` em `plugin.tsx` | **Portado** | Doca em `hermes-bots:routines` enquanto o painel de Bots está na tela (`host.paneVisibility`), com fallback para a borda direita em desktops antigos. |
| `api.ts` — `OngoingBoard`/`OngoingRow`/`OngoingPayload`, `ongoingKey`, `fetchOngoing`, `$pendingOpenTask` | **Portado** | Mínimo aditivo; mantive o comportamento próprio desta base (filtro de heartbeat e default de `$lanesByProfile`) sem trazer mudanças não relacionadas da linha `rel`. |
| `i18n.ts` — bloco `ongoing` no tipo + `en`/`ja`/`zh`/`zh-hant` + locale `pt` | **Portado** | `pt` monta sobre `en` só com `unavailable`/`loadFailed`/`retry`. Strings de outras áreas (marca "Hermes" etc.) preservadas como estão nesta base. |
| `board.tsx` — consumo de `$pendingOpenTask` + `takePendingOpenTask` | **Portado** | Clique numa linha estaciona `{board,id}`; a página adota o board e abre o drawer, consumindo uma vez. |
| `types.ts` — `blocked_at` em `KanbanTask` | **Portado** | Necessário para envelhecer card bloqueado a partir do evento de bloqueio. |
| `tests/plugins/test_kanban_ongoing_bot.py` (5 testes) | **Portado** | Cobre 400 sem assignee, 404 de board, soma em todos os boards, filtro de board e bot vazio. |
| `apps/desktop/src/plugins/kanban/ongoing.test.tsx` | **Portado** | Ordenação/tons/idade + render do painel. |
| `apps/desktop/src/plugins/kanban/plugin-ongoing-pane.test.tsx` | **Portado** | Contrato de registro do painel + árvore de render/data. |
| Kill switch `PORTAL_SHELL_RELEASE_ENABLED` | **Já existia (permanece `false`)** | Não reativei o shell novo; `apps/shared/src/portal-shell-flag.ts` intocado. |
| `.github/`, dependências, `config.yaml` do HOME | **Não se aplica** | Fora do escopo por regra do brief; nenhum arquivo desses foi tocado. |

## Arquivos tocados

Modificados (rastreados):

- `plugins/kanban/dashboard/plugin_api.py` (+97)
- `apps/desktop/src/plugins/kanban/api.ts` (+42)
- `apps/desktop/src/plugins/kanban/board.tsx` (+38)
- `apps/desktop/src/plugins/kanban/i18n.ts` (+95 / −1)
- `apps/desktop/src/plugins/kanban/plugin.tsx` (+91)
- `apps/desktop/src/plugins/kanban/types.ts` (+3)

Novos (não rastreados antes do commit):

- `apps/desktop/src/plugins/kanban/ongoing.tsx` (354 linhas)
- `apps/desktop/src/plugins/kanban/ongoing.test.tsx` (251 linhas)
- `apps/desktop/src/plugins/kanban/plugin-ongoing-pane.test.tsx` (396 linhas)
- `tests/plugins/test_kanban_ongoing_bot.py` (174 linhas)
- `PAINELBEE4ONGOING.md` (este relatório)

## Provas

### 1. pytest (backend)

```
$ python -m pytest tests/plugins/test_kanban_ongoing_bot.py -q
.....                                                                    [100%]
5 passed in 13.13s
```

(Também via runner canônico: `scripts/run_tests.sh tests/plugins/test_kanban_ongoing_bot.py`
→ `5 tests passed, 0 failed`.)

### 2. typecheck

```
$ cd apps/desktop && pnpm run typecheck
$ node scripts/typecheck.mjs
```

Sem erros (exit 0). (Instalação feita com o pnpm fixado do repo, `12.15.0`, e Node `26.12.1`,
via `source ./activate`; `pnpm install --frozen-lockfile`.)

### 3. vitest dos dois arquivos portados

```
$ pnpm exec vitest run --project ui \
    src/plugins/kanban/ongoing.test.tsx \
    src/plugins/kanban/plugin-ongoing-pane.test.tsx

 Test Files  2 passed (2)
      Tests  24 passed (24)
   Duration  35.24s
```

### 4. build:webapp

```
$ cd apps/desktop && pnpm run build:webapp
built /srv/bee-data/dev/bee-runs/PAINELBEE4ONGOING-dev/apps/desktop/dist-webapp/index.html
EXIT=0
```

Caminho do `dist-webapp` construído:

```
/srv/bee-data/dev/bee-runs/PAINELBEE4ONGOING-dev/apps/desktop/dist-webapp
```

### 5. `git diff --stat` final (antes do commit)

```
 apps/desktop/src/plugins/kanban/api.ts     | 42 +++++++++++++
 apps/desktop/src/plugins/kanban/board.tsx  | 38 ++++++++++++
 apps/desktop/src/plugins/kanban/i18n.ts    | 95 ++++++++++++++++++++++++++++-
 apps/desktop/src/plugins/kanban/plugin.tsx | 91 ++++++++++++++++++++++++++++
 apps/desktop/src/plugins/kanban/types.ts   |  3 +
 plugins/kanban/dashboard/plugin_api.py     | 97 ++++++++++++++++++++++++++++++
 6 files changed, 365 insertions(+), 1 deletion(-)
```

Mais os 4 arquivos novos listados acima (1.175 linhas somadas).
