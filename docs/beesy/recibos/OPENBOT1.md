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

## Ressalvas fechadas (OPENBOT1F)

Fecha os três pontos do parecer sobre o head `2d08fb8f`, sem tocar no painel aprovado nem no
backend/rota `GET /ongoing`.

### 1) Idade em toda linha

`apps/desktop/src/plugins/kanban/ongoing.tsx` (`BotRow`): a idade deixou de ser exclusiva do
bloqueado. Agora `blocked` usa `blocked_at` (como antes) e `running`/`review`/`queue` usam
`created_at`; o formato do rótulo (`for 2 h 10`, `for 1 d 6 h`) e o `now` do payload continuam os
mesmos. Toda linha ativa do painel passa a mostrar idade.

Testes em `ongoing.test.tsx` (render real do `OngoingPane`): (a) `running` → idade de `created_at`;
(b) fila (`scheduled`) → idade; (c) `blocked` com `created_at` e `blocked_at` diferentes →
assere o rótulo do `blocked_at` e a ausência do rótulo do `created_at`.

Prova por mutação do (a) — voltar ao comportamento antigo deixa o teste VERMELHO:

```
$ pnpm exec vitest run --project ui src/plugins/kanban/ongoing.test.tsx -t "running row"
 ❯ src/plugins/kanban/ongoing.test.tsx:204:25
    204|     expect(await screen.findByText('for 2 h 10')).toBeTruthy()
 Test Files  1 failed (1)
      Tests  1 failed | 11 skipped (12)
EXIT=1
```

Reproduzido no host da rodada OPENBOT1F2 (mesmo comando, mesma saída, `EXIT=1`). Mutação desfeita
com `git checkout -- ongoing.tsx`; o arquivo voltou a `blocked ? blocked_at : created_at` e os 12
testes passam.

### 2) R1 — banner âmbar sem ícone

Removido `<Codicon name="warning" size="0.8rem" />` do banner de `waiting`; texto, layout e
destaque por cor (`#FFA426`) preservados, nenhum outro ícone introduzido. O banner ganhou
`data-testid="ongoing-waiting-banner"` só para a asserção.
Teste em `ongoing.test.tsx` (d): o banner renderiza o texto `waiting(n)` e não contém `svg` nem
`.codicon`.

### 3) R2 — adoção cross-board com teste

O consumo de `$pendingOpenTask` foi extraído para `takePendingOpenTask()` em
`apps/desktop/src/plugins/kanban/board.tsx`: troca `$boardSlug` quando o quadro difere, limpa o
átomo uma única vez e devolve `{board, id}` (ou `null`). O `useEffect` da página apenas chama a
função e faz `setOpenId(taken.id)` — comportamento observável idêntico.
Testes em `pending-open-task.test.ts`: ida-e-volta (segunda chamada devolve `null`), quadro
diferente troca o slug, quadro igual não troca, e `null` não navega nem mexe no slug.

### Gates

Node do host é 22.x (engine do desktop pede >=26), por isso `--config.engine-strict=false`.
O pytest de `tests/plugins/test_kanban_ongoing_bot.py` é dominado por setup (import de
`hermes_cli`/`plugin_api`) e varia de 30 s a >300 s conforme a carga do host; rodado com
`HERMES_TEST_FILE_TIMEOUT=900` para não ser morto pelo teto de 300 s do runner.

```
$ cd apps/desktop
$ pnpm install --frozen-lockfile --config.engine-strict=false
Done in 8.6s using pnpm v12.15.0
EXIT=0

$ pnpm run typecheck
EXIT=0

$ pnpm run lint
✖ 395 problems (0 errors, 395 warnings)
EXIT=0

$ pnpm exec vitest run --project ui src/plugins/kanban
 Test Files  13 passed (13)
      Tests  107 passed (107)
EXIT=0

$ pnpm run i18n:keys
$ node scripts/i18n-keys.mjs
wrote .../locales/_keys.desktop.json
EXIT=0

$ HERMES_TEST_FILE_TIMEOUT=900 scripts/run_tests.sh tests/plugins/test_kanban_ongoing_bot.py
=== Summary: 1 files, 5 tests passed, 0 failed (100% complete) in 81.0s (16 workers) ===
EXIT=0
```

### `git status --porcelain`

```
M  apps/desktop/src/plugins/kanban/board.tsx
M  apps/desktop/src/plugins/kanban/ongoing.test.tsx
M  apps/desktop/src/plugins/kanban/ongoing.tsx
A  apps/desktop/src/plugins/kanban/pending-open-task.test.ts
M  docs/beesy/recibos/OPENBOT1.md
```

Só os arquivos esperados; `package.json`/lockfile intactos.

Sem PNG nesta rodada (prova visual já no PR #77).
