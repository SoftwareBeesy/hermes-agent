# OPENBOT1 — prints do painel por bot

Prova visual (LAB isolado) do painel **Em andamento** do PR #76 mostrando as atividades do bot do
chat aberto, agregadas em **todos os quadros**, com contagens conferidas direto no `kanban.db`.

## Ambiente

```
$ node -v
v22.23.5
$ pnpm -v
12.15.0
$ uv --version
uv 0.13.8 (x86_64-unknown-linux-gnu)
$ git rev-parse --short=12 HEAD
2d08fb8f5c2b
```

LAB: `/home/dev/openbot1-lab` (`home/` = `HERMES_HOME`, `kanban/` = `HERMES_KANBAN_HOME`).
Nada foi escrito em `~/.hermes/` real, nem no `kanban` real.

Perfis criados no LAB (default + 3 bots; `profile list`):

```
 ◆default
  bot-alfa
  bot-beta
  bot-gama
```

`$LAB/home/config.yaml` (trechos relevantes):

```yaml
webapp:
  enabled: true
  host: 127.0.0.1
  port: 9131
kanban:
  dispatch_in_gateway: false
  review_dispatch: false
  auto_decompose: false
  notify_in_gateway: false
  reconcile_orphans: false
```

O kanban não roda dispatcher/reconciler para as contagens não mudarem durante a captura.

## Semeadura

Script `$LAB/seed.py`, executado com `HERMES_KANBAN_HOME=$LAB`, usando `create_board` +
`create_task` e `UPDATE` direto em `tasks`/`task_events` para fixar status, `block_kind` e idade
dos bloqueios. Dois quadros, quatro cards por bot:

```
$ HERMES_KANBAN_HOME=$LAB uv run python $LAB/seed.py
alfa: Alfa Board
beta: Beta Board
```

| board | id | assignee | status | block_kind | title |
|---|---|---|---|---|---|
| alfa | `t_f17f91b2` | bot-alfa | blocked | needs_input | Alfa: precisa da sua decisao |
| alfa | `t_aa547378` | bot-alfa | ready | — | Alfa: pronto para rodar |
| alfa | `t_681fd245` | bot-alfa | running | — | Alfa: worker rodando |
| alfa | `t_3fe2c235` | bot-beta | blocked | capability | Alfa: falta capability |
| alfa | `t_bcf90b5e` | bot-beta | triage | — | Alfa: triagem |
| beta | `t_5e06e156` | bot-alfa | blocked | dependency | Beta: depende de outro card |
| beta | `t_e75e334f` | bot-alfa | review | — | Beta: esperando review |
| beta | `t_a2153ee6` | bot-alfa | scheduled | — | Beta: agendado |
| beta | `t_8681eebc` | bot-beta | todo | — | Beta: a fazer |

Cards do `bot-gama` ficaram fora de propósito: a prova do estado vazio.

## Contagens no banco (fonte de verdade)

Mesma consulta do brief, via `sqlite3` do Python (o CLI `sqlite3` não está no ambiente):

```sql
SELECT status, COUNT(*) FROM tasks WHERE assignee=?
  AND status IN ('running','review','blocked','ready','scheduled','todo','triage')
  GROUP BY status ORDER BY status
```

```
[bot-alfa] alfa: [('blocked',1),('ready',1),('running',1)]
[bot-alfa] beta: [('blocked',1),('review',1),('scheduled',1)]
[bot-beta] alfa: [('blocked',1),('triage',1)]
[bot-beta] beta: [('todo',1)]
[bot-gama] alfa: []
[bot-gama] beta: []
```

## Painel na tela

Webapp servido em `http://127.0.0.1:9131` com link de launch de uso único (60 s). Harness
Playwright 1.66.0 fora do worktree, Chromium 1255, viewport 1600×1000. O script
`$LAB/harness/capture.mjs`:

1. dispensa “Let's get you setup” (`I'll choose a provider later`) e o diálogo de uso (`No thanks`);
2. liga o plugin desktop **Kanban** (ver Desvios) em `#/capabilities?tab=plugins`;
3. abre **Bots** → clica no chat do bot → clica na aba **IN PROGRESS**;
4. lê o `innerText` do painel e tira o print da janela inteira.

### Bot Alfa — 2 executando / 2 bloqueados / 2 na fila

`innerText` do painel:

```
IN PROGRESS
bot bot-alfa · live kanban data, measured at 10:49 PM
1 activity waiting on you
RUNNING
2
Alfa: worker rodando
Alfa Board
Beta: esperando review
Beta Board
BLOCKED
2
Alfa: precisa da sua decisao
Alfa Board
for 1 d 6 h
WAITING ON YOU
Beta: depende de outro card
Beta Board
for 5 h 10
DEPENDENCY
QUEUED
2
Alfa: pronto para rodar
Alfa Board
Beta: agendado
Beta Board
```

![Bot Alfa](openbot1-prints/1-bot-alfa.png)

### Bot Beta — 0 executando / 1 bloqueado / 2 na fila

```
IN PROGRESS
bot bot-beta · live kanban data, measured at 10:49 PM
1 activity waiting on you
BLOCKED
1
Alfa: falta capability
Alfa Board
for 2 h 10
STUCK
QUEUED
2
Alfa: triagem
Alfa Board
Beta: a fazer
Beta Board
```

![Bot Beta](openbot1-prints/2-bot-beta.png)

### Bot Gama — 0 / 0 / 0 (estado vazio)

```
IN PROGRESS
bot bot-gama · live kanban data, measured at 10:49 PM

This bot has nothing in progress.
```

![Bot Gama vazio](openbot1-prints/3-bot-gama-vazio.png)

## Tela × banco

| bot | tela (RUNNING / BLOCKED / QUEUED) | banco (running / blocked / fila) | confere |
|---|---|---|---|
| bot-alfa | 2 / 2 / 2 | running=2 (running+review), blocked=2, fila=2 (ready+scheduled) | sim |
| bot-beta | 0 / 1 / 2 | blocked=1 (capability→stuck), fila=2 (triage+todo) | sim |
| bot-gama | — / — / — (vazio) | 0 / 0 / 0 | sim |

O card `Beta: esperando review` aparece sob **RUNNING** e o `Alfa: falta capability` sob
**BLOCKED** com tag **STUCK**; `dependency` não entra em `waiting` (`1 activity waiting on you`).
O banner do topo usa o perfil do chat focado (`bot bot-<perfil>`), não o quadro da página do kanban.

## Contrato da rota

Também conferido em processo, sem webapp, para os três perfis:

```
$ LAB=$HOME/openbot1-lab HERMES_KANBAN_HOME=$HOME/openbot1-lab \
  HERMES_HOME=$HOME/openbot1-lab/home uv run python - <<'PY'
from plugins.kanban.dashboard import plugin_api as p
for bot in ('bot-alfa','bot-beta','bot-gama'):
    d = p._collect_ongoing(bot, None)
    print(bot, d['counts'], {k: len(v) for k, v in d['groups'].items()})
PY
bot-alfa {"blocked": 2, "queue": 2, "running": 2, "waiting": 1} {'running': 2, 'blocked': 2, 'queue': 2}
bot-beta {"blocked": 1, "queue": 2, "running": 0, "waiting": 1} {'running': 0, 'blocked': 1, 'queue': 2}
bot-gama {"blocked": 0, "queue": 0, "running": 0, "waiting": 0} {'running': 0, 'blocked': 0, 'queue': 0}
```

## Desvios do brief (registrados)

- `hermes webapp` nesta versão **não aceita `--port`** (não está no `--help`); a porta veio do
  `config.yaml` do LAB (9131).
- `hermes profile create` precisou de `--no-alias --no-skills`; a semeadura de plugins default
  estourou `timed out after 120s`, mas os três perfis foram criados e listados.
- Node do ambiente é 22.23.5 e o engine do repo pede `>=26`; o install usado foi
  `pnpm install --frozen-lockfile --config.engine-strict=false` (exit 0), sem tocar em
  `package.json`/lockfile.
- O plugin desktop **Kanban** vem `defaultEnabled: false`; sem ligá-lo o painel não registra e a
  aba **IN PROGRESS** não existe. Foi ligado em **Capabilities → Plugins** (switch do card
  “Kanban”). Com o plugin ligado, a aba aparece, mas a aba ativa continua **SCHEDULED JOBS** —
  foi preciso clicar em **IN PROGRESS** para o painel renderizar.
- O link de launch do webapp é de uso único e expira em 60 s; cada execução do harness pediu um
  link novo imediatamente antes do `page.goto`.

## Arquivos desta prova

- `docs/beesy/recibos/OPENBOT1-PRINTS.md`
- `docs/beesy/recibos/openbot1-prints/1-bot-alfa.png` (1600×1000, 52 KB)
- `docs/beesy/recibos/openbot1-prints/2-bot-beta.png` (1600×1000, 41 KB)
- `docs/beesy/recibos/openbot1-prints/3-bot-gama-vazio.png` (1600×1000, 32 KB)

Nenhum arquivo de código do produto foi alterado:

```
$ git status --porcelain
?? docs/beesy/recibos/openbot1-prints/
$ git diff --stat HEAD -- . ':!docs/beesy/recibos'
(sem saída)
```
