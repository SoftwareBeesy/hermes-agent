# OPENBOT1 — recibo

## Diagnóstico (fechado no brief, não reaberto)

O painel "Em andamento" (`hermes-bots:ongoing`) lia as atividades de **um quadro só**,
derivadas do `$boardSlug` da página do kanban. Quem manda no painel é o **bot do chat aberto**
(`host.state.focusedSessionProfile`), que pode ter cards em vários quadros ao mesmo tempo; a
frente por quadro, portanto, escondia trabalho vivo do bot focado.

## Conserto

- `plugins/kanban/dashboard/plugin_api.py`: nova rota `GET /ongoing?assignee=<perfil>&board=<slug>`
  com `assignee` obrigatório (400 explícito). Sem `board`, varre todos os quadros ativos
  (`list_boards(include_archived=False)`); com `board`, resolve/valida o quadro (404). Em cada
  quadro usa `list_tasks(assignee=…)` e mantém só os status vivos
  `running|review|blocked|ready|todo|triage|scheduled`; `done`/`archived` ficam de fora.
  Agrupa em `running` (running antes de review, mais velho primeiro), `blocked`
  (`needs_input`/`capability` → genérico → `dependency`, mais velho primeiro) e `queue`
  (ordem do dispatcher: priority DESC, created_at ASC). `blocked_at` vem de
  `task_events(kind='blocked')`; `counts.waiting` exclui `dependency`.
- `apps/desktop/src/plugins/kanban/api.ts`: `OngoingBoard`/`OngoingRow`/`OngoingPayload`,
  `$pendingOpenTask`, `ongoingKey` (scope no índice 2, `board ?? 'all'`) e `fetchOngoing`
  (URL montada à mão, sem `withBoard`, porque o painel cobre todos os quadros).
- `apps/desktop/src/plugins/kanban/ongoing.tsx`: modelo por bot. `buildBotOngoing` puro ordena
  os grupos, `BotRow` é um `button` focável com chip do quadro, idade e tag de status; o clique
  faz `$pendingOpenTask.set({board,id})` e `host.navigate('/kanban')`. O painel reage a
  `focusedSessionProfile` (sem perfil → `pickBot`; readout vazio → `empty`; banner `waiting(n)`).
- `apps/desktop/src/plugins/kanban/board.tsx`: consome `$pendingOpenTask` uma vez por navegação
  (`$boardSlug.set(board)` quando difere; `setOpenId(id)`; limpa o atom).
- `apps/desktop/src/plugins/kanban/i18n.ts`: chaves de `ongoing` reescritas nos quatro bundles
  (en/ja/zh/zh-hant).

Testes: `ongoing.test.tsx` (ordem/idade/vazio do modelo portados para o bot),
`plugin-ongoing-pane.test.tsx` (painel real: perfil A → perfil B, sem perfil, vazio e clique) e
`tests/plugins/test_kanban_ongoing_bot.py` (rota). Alvo de CI:
`.github/beesy-ci-targets/kanban-openbot1.txt`.

Commit do conserto: `54a51ea61bedaa774bf605bf816bf7e84b3a2633`.

## Aceite

### `pnpm install --frozen-lockfile`

```
$ pnpm install --frozen-lockfile
Done in 15.7s using pnpm v12.15.0
EXIT=0
```

### `pnpm run typecheck`

```
$ cd apps/desktop && pnpm run typecheck
EXIT=0
```

### `pnpm run lint`

```
$ pnpm run lint
✖ 395 problems (0 errors, 395 warnings)
EXIT=0
```

Os 395 avisos são de estilo (o repo não trata warning como erro); 0 erros.

### `vitest run --project ui src/plugins/kanban`

```
$ pnpm exec vitest run --project ui src/plugins/kanban
Test Files  12 passed (12)
     Tests  99 passed (99)
EXIT=0
```

### `pnpm run i18n:keys`

```
$ pnpm run i18n:keys
$ node scripts/i18n-keys.mjs
wrote /srv/bee-data/dev/bee-runs/OPENBOT1-dev/locales/_keys.desktop.json
EXIT=0
```

### `uv sync --frozen --group dev`

```
$ uv sync --frozen --group dev
 + websockets==15.0.1
EXIT=0
```

### `scripts/run_tests.sh tests/plugins/test_kanban_ongoing_bot.py`

```
$ scripts/run_tests.sh tests/plugins/test_kanban_ongoing_bot.py
[100.0% |     5/~5 | ✓5 | ✗0] ✓ tests/plugins/test_kanban_ongoing_bot.py (5✓, 16.6s)
=== Summary: 1 files, 5 tests passed, 0 failed (100% complete) ===
EXIT=0
```

### Payload real (dois perfis)

`HERMES_HOME` temporário; quadro default + quadro `beta` (`Beta Board`); cards
`running`, `review`, `blocked(needs_input)`, `blocked(dependency)`, `ready`, `done`, um card do
`jarvis` e dois cards no `beta` (`running`, `scheduled`).

```
{"profile": "bee-dev", "boards": [{"slug": "default", "name": "Default"},
  {"slug": "beta", "name": "Beta Board"}],
 "counts": {"running": 3, "blocked": 2, "queue": 2, "waiting": 1},
 "running": ["Worker rodando", "Worker no beta", "Esperando review"],
 "blocked": [["Precisa de decisão", "needs_input"],
             ["Dependência de outro card", "dependency"]],
 "queue": ["Fila alta", "Agendado no beta"]}

{"profile": "nobody", "boards": [{"slug": "default", "name": "Default"},
  {"slug": "beta", "name": "Beta Board"}],
 "counts": {"running": 0, "blocked": 0, "queue": 0, "waiting": 0},
 "running": [], "blocked": [], "queue": []}
```

Conferência no banco (mesma consulta do brief; `sqlite3` CLI não está no ambiente, executei a
consulta via `sqlite3` do Python):

```
$ sqlite3 <board>/kanban.db "select status, count(*) from tasks where assignee='<perfil>' group by 1"
-- default (bee-dev)
('blocked', 2) ('done', 1) ('ready', 1) ('review', 1) ('running', 1)
-- beta (bee-dev)
('running', 1) ('scheduled', 1)
-- nobody/default
(0,)
```

## Decisões

- `counts.waiting` conta só bloqueios que **são do bot** (`needs_input`/`capability`/genérico);
  `dependency` fica fora porque a bola está com outro card, não com o humano.
- O modelo por frentes do painel do quadro foi substituído pelo modelo por bot; os casos de
  ordem, idade e vazio foram portados para `ongoing.test.tsx`.
- Mantidos o registro do painel, `ONGOING_ID`, `KanbanCount`, a marca/tema e o recorte por
  `paneVisibility('hermes-bots:pane')`.
