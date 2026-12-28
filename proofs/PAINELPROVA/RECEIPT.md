# PAINELPROVA — proof receipt

Captured: 2026-12-28 21:43–21:47 UTC
Repo: `/srv/bee-data/dev/bee-runs/PAINELPROVA-dev`
Branch: `front/PAINELPROVA-dev-a77c205e8db`
HEAD: `a77c205369b1795ed4d2c74760b1277ad04d0c43`
LAB home: `/srv/bee-data/tmp/dev/PAINELPROVA/lab-home`
Product changes: none. Only `proofs/PAINELPROVA/` was added.

## What the screenshots prove

- **01 — Painel A**: shows A's focused conversation, with two running cards: A's own `[captura] Conferir painel da conversa A` and A's delegated `[revisao] Aprovar texto da conversa A` marked `com painel-b`. It also shows A's blocked card, A's recent done cards, and the delegated done card `[deploy] Publicar previa do painel` (`com painel-b`) under `CONCLUÍDOS`.
- **02 — Painel B**: shows B's focused conversation and only B's cards: one running, two queued, one done. There is no A card and no `Sem conversa` block.
- **03 — Sem conversa**: same A readout with the sidebar hidden so the full pane is visible; shows `Sem conversa 2` with the two legacy cards that have no `session_id`.
- **04 — fresh profile**: a fresh Chromium profile enters Bot Mode and the `EM ANDAMENTO` pane is already open (tab `aria-selected="true"`) without clicking the tab. `HTML_LANG` is `pt`; the title is `EM ANDAMENTO`; the body is Portuguese (`Este bot não tem nada em andamento.`).

The pane is conversation-scoped: A and B render different data, A sees its cross-bot delegation, B does not see A's conversation, and only A has legacy `Sem conversa` cards.

## Locale setup

The bundled desktop locale set had no usable `pt` desktop pack, so `display.language: pt` fell back. Minimal user overlays were added outside the repo:

- `/srv/bee-data/tmp/dev/PAINELPROVA/lab-home/locales/pt.desktop.yaml`
- `/srv/bee-data/tmp/dev/PAINELPROVA/lab-home/profiles/painel-a/locales/pt.desktop.yaml`
- `/srv/bee-data/tmp/dev/PAINELPROVA/lab-home/profiles/painel-b/locales/pt.desktop.yaml`

They contain `common.save: "Salvar"`, which makes the backend report Portuguese with `surfaces: ['core','tui','desktop']`. The gateway was restarted after adding them. Browser proof: `html lang="pt"`; panel title `EM ANDAMENTO`.

## Fixture note (important)

This LAB uses the mock model, which returns plain text. The kanban dispatcher correctly rejected those workers as protocol violations and auto-blocked the seeded `running`/`ready` cards. To keep deterministic screenshot data, the isolated LAB was paused and the fixture statuses were restored on the root board:

```bash
HERMES_HOME=/srv/bee-data/tmp/dev/PAINELPROVA/lab-home \
scripts/run-in-hermes-env python3 -m hermes_cli.main pause \
  --reason "PAINELPROVA screenshot lab: hold kanban dispatch"
```

The screenshots prove pane rendering, scoping, locale, and the same-conversation/delegation behavior. They do not claim a real model run completed.

## Board and sessions

Board: `/srv/bee-data/tmp/dev/PAINELPROVA/lab-home/kanban.db` (root board, table `tasks`).

- A: `painel-a`, focused session `painel-painel-a-5a55de4e75`
- B: `painel-b`, focused session `painel-painel-b-c64a459e21`

Status groups were queried with the pane's own bucket rules:

```sql
-- live: running|review, blocked, ready|todo|triage|scheduled
-- done: status='done' AND completed_at >= now-86400
SELECT
  SUM(status IN ('running','review'))                                      AS running,
  SUM(status = 'blocked')                                                  AS blocked,
  SUM(status IN ('ready','todo','triage','scheduled'))                     AS queue,
  SUM(status = 'done' AND completed_at >= :since)                          AS done,
  SUM(session_id = :session)                                               AS in_conversation,
  SUM(session_id IS NULL)                                                  AS no_conversation,
  SUM(status IN ('running','review','blocked','ready','todo','triage','scheduled')
      AND assignee <> :bot)                                                AS delegated
FROM tasks
WHERE (assignee = :bot OR created_by = :bot)
  AND status <> 'archived'
  AND (status IN ('running','review','blocked','ready','todo','triage','scheduled')
       OR (status = 'done' AND completed_at >= :since));
```

Result:

| bot | running | blocked | queue | done | in_conversation | no_conversation | delegated |
|---|---:|---:|---:|---:|---:|---:|---:|
| painel-a | 2 | 2 | 1 | 2 | 5 | 2 | 1 |
| painel-b | 2 | 0 | 2 | 2 | 4 | 0 | 0 |

Raw rows include cross-conversation delegations. The rendered pane filters to the focused session; the screenshots show these in-conversation counts:

| pane | running | blocked | queue | done | rendered header |
|---|---:|---:|---:|---:|---|
| A | 2 | 1 | 0 | 2 | `Em execução 2 · Parados 1 · Na fila 0 · Prontos 2 · 1 com outro · 2 sem conversa` |
| B | 1 | 0 | 2 | 1 | `Em execução 1 · Parados 0 · Na fila 2 · Prontos 1` |

A's two legacy no-session rows are split into `Sem conversa 2`; they are not counted in A's in-conversation header. B's raw running/done counts each include one row from A's conversation (the delegated task and its completion), which B's focused pane correctly hides.

## Evidence excerpts from the captured DOM

A pane:

```text
Em execução 2 · Parados 1 · Na fila 0 · Prontos 2 · 1 com outro · 2 sem conversa
[revisao] Aprovar texto da conversa A
com painel-b
[deploy] Publicar previa do painel
com painel-b
Sem conversa
2
[triagem] Revisar cartoes antigos
[backlog] Arquivar cartoes orfaos
```

B pane:

```text
Em execução 1 · Parados 0 · Na fila 2 · Prontos 1
[docs] Escrever roteiro da demonstracao
[docs] Revisar capturas da conversa B
[deploy] Preparar ambiente de demonstracao
[deploy] Validar previa publicada
```

Fresh profile:

```text
html lang: pt
EM ANDAMENTO tab aria-selected: true
bot default · dados do kanban ao vivo
Este bot não tem nada em andamento.
```

## Commands used

Mint a fresh one-use link (link is valid for 60 seconds; one per Playwright context):

```bash
LINK=$(HERMES_HOME=/srv/bee-data/tmp/dev/PAINELPROVA/lab-home \
  HERMES_WEBAPP_DIST=/srv/bee-data/dev/bee-runs/PAINELPROVA-dev/apps/desktop/dist-webapp \
  scripts/run-in-hermes-env python3 -m hermes_cli.main webapp --no-open 2>&1 | tail -1 | tr -d ' ')
```

Capture A/B/sem-conversa:

```bash
scripts/run-in-hermes-env node \
  /srv/bee-data/tmp/dev/PAINELPROVA/capture-final.mjs \
  "$LINK" /srv/bee-data/tmp/dev/PAINELPROVA/app-data-final-ab \
  /srv/bee-data/tmp/dev/PAINELPROVA/final-shots ab
```

Capture fresh profile (fresh Chromium user-data dir, new link):

```bash
scripts/run-in-hermes-env node \
  /srv/bee-data/tmp/dev/PAINELPROVA/capture-final.mjs \
  "$LINK" /srv/bee-data/tmp/dev/PAINELPROVA/app-data-final-fresh \
  /srv/bee-data/tmp/dev/PAINELPROVA/final-shots fresh
```

Capture `03` with the sidebar hidden (same A state; UI control `Hide sidebar`, no data mutation):

```bash
scripts/run-in-hermes-env node \
  /srv/bee-data/tmp/dev/PAINELPROVA/capture-03.mjs \
  "$LINK" /srv/bee-data/tmp/dev/PAINELPROVA/app-data-final-03 \
  /srv/bee-data/tmp/dev/PAINELPROVA/final-shots/03-sem-conversa-final.png
```

## Artifacts

All are 1600×1000 PNGs in `proofs/PAINELPROVA/`:

| file | sha256 |
|---|---|
| `01-conversa-a-painel.png` | `e31c233dfe36f346287fc012267d878908ef235eff1b3562adf2faf7b1399158` |
| `02-conversa-b-painel.png` | `87ac1ea60f1cc538e88471a7b9cd3617c4dd3969ecf45faed1e2adb3d0790457` |
| `03-sem-conversa.png` | `eea90bcda8dbd6a1b0bf98d02e09581dc0dca4dce324bf086d9d67fa9da5e151` |
| `04-perfil-novo-painel-aberto.png` | `cbf9946c3a4a9813ba34b6a91c5cd8ca0d8156d5e5cdbc9281f35aa2b75275bc` |

Absolute paths:

- `/srv/bee-data/dev/bee-runs/PAINELPROVA-dev/proofs/PAINELPROVA/01-conversa-a-painel.png`
- `/srv/bee-data/dev/bee-runs/PAINELPROVA-dev/proofs/PAINELPROVA/02-conversa-b-painel.png`
- `/srv/bee-data/dev/bee-runs/PAINELPROVA-dev/proofs/PAINELPROVA/03-sem-conversa.png`
- `/srv/bee-data/dev/bee-runs/PAINELPROVA-dev/proofs/PAINELPROVA/04-perfil-novo-painel-aberto.png`

## LAB state after capture

Left running for inspection:

- webapp/gateway: PID `3185673` on `http://127.0.0.1:4957`
- mock provider: PID `3055698` on `http://127.0.0.1:4987`
- `HERMES_HOME=/srv/bee-data/tmp/dev/PAINELPROVA/lab-home`
- kanban dispatcher remains paused by `lab-home/ESTOP` (`hermes resume` lifts it)
