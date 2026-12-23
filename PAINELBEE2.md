# PAINELBEE2 — Rebrand Hermes v1.0.0 → bee.bot

## Base (proven)
- Run: `PAINELBEE2-dev`, branch `front/PAINELBEE2-dev-c06b9a772d9`.
- Base root commit: `f28252b8` — `base: árvore exata do Hermes v1.0.0 (2e0157dd93)`.
- `git rev-parse HEAD^{tree}` = `92b4218df357eb66aac9c2b5184ef212bf77b39c` (the exact
  v1.0.0 tree from upstream `NousResearch/Hermes-Agent@2e0157dd930767521e3f9ed1a7f61a7b59a0576d`).
- This avoids the PAINELBEE1 failure: that run's base was `93039f4f` (wrong tree) and its
  final tree drifted; here the app boots from the exact v1.0.0 tree.

## Items

### 1. Classic layout only — DONE
- `apps/shared/src/portal-shell-flag.ts`: `PORTAL_SHELL_RELEASE_ENABLED = false`.
- The engine already ignores the saved choice when the kill switch is off
  (`resolvePortalPreferred` returns `forced === true`), so the saved layout preference is
  ignored and the app always falls to classic. The `?shell=redesign` dev escape hatch remains.
- `apps/desktop/src/store/shell-variant.test.ts` updated to the off-release contract
  (default classic, stored opt-in ignored, forced-preview still works) — 8/8 pass.

### 2. Brand bee.bot — DONE (in-app)
- `apps/desktop/index.html`: `<title>bee.bot</title>`.
- `apps/desktop/electron/main.ts`: `APP_NAME` default `'bee.bot'`; all four window
  `title: 'bee.bot'`; About panel + copyright `© 2026 bee.bot`; "already running" and
  "runtime missing" strings rebranded.
- `apps/desktop/src/components/brand-mark.tsx`: uses the bee.bot mark; no theme-split.
- `apps/desktop/public/apple-touch-icon.png`: replaced with the bee.bot 1024×1024 icon
  (also written to `dist-webapp/` by the build, which `electron/app-icon.ts` resolves for the
  window/dock icon).

### 3. Visible texts / Agents → Bots — DONE (en) + REPORTER CUT
- Boot, first-run, onboarding and shared-metrics copy rebranded to bee.bot.
- `en.ts` string values rebranded (see item 4); nav labels changed to Bots:
  `agents: 'Bots'`, `allAgents: 'All bots'`, `moreAgents` → "more bots",
  `agentLabel: 'Bot'`, `Close/Open/Expand bots`; onboarding title "Set up your bot".
- Residual (reported, not silently ignored): lowercase "agent" wording in technical strings
  (agent backend, subagent, agent settings) left intact; the lowercase `hermes` CLI binary
  reference (`sshHermesPathDesc`) left intact because it names the real command.

### 4. No visible "Hermes"/"Nous" (en) — DONE for English
- `\bHermes\b`/`\bNous\b` replaced with `bee.bot` inside all English copy
  (`en.ts`, `en_boot.ts`, `en_first_run.ts`, `en_onboarding.ts`, `en_shared_metrics.ts`).
- Zero visible capital `Hermes`/`Nous` remain in `en.ts`; the only remaining matches are
  object keys (`updateHermes`, `restartHermes`, `reviewedByNous`, …) whose values are now
  "bee.bot". Keys/identifiers were not renamed (per brief).
- **Cut/scope:** other locales (`es,de,fr,ja,ru,zh,zh-hant,ar`) still contain Hermes/Nous;
  the brief scopes to `en` + `pt-BR` (no `pt-BR` locale exists), so they were left.

### 5. Telemetry offer not shown — DONE
- `apps/desktop/src/store/shared-metrics.ts`: `sharedMetricsOfferPending()` returns `false`
  via `SHARED_METRICS_OFFER_ENABLED = false`, so neither the first-run prompt nor the composer
  strip shows even when an older backend answers `decided: false`.
- `apps/desktop/src/components/onboarding/guide.tsx` now gates its consent block on the same
  predicate (onboarding is never blocked by the offer).
- Share label is "Share with bee.bot". Backend default is already off
  (`hermes_cli/observability/shared_metrics_config_off_default.py`): nothing is sent.

### 6. Sidebar shows bot/repo names — ALREADY IN BASE (proven)
- Bots: `apps/desktop/src/plugins/hermes-bots/bot-row.tsx:285` renders `displayName(bot, meta)`
  next to the avatar in each sidebar row.
- Repos: the projects sidebar builds labelled rows (`apps/desktop/src/app/chat/sidebar/projects/model.ts`)
  and the global nav row renders a text label, not only a glyph
  (`apps/desktop/src/app/chat/sidebar/simplified-global-nav.tsx:197`).

### 7. Suites > Repos > Bots, from machine repos — PARTIAL (reported)
- Base already derives repos from the machine: `apps/desktop/src/store/projects.ts:1153`
  (`GET /api/chat/workspaces?scan=1`) using `desktop.repo_scan_roots` (settings, lines 1004-1009),
  and builds a dynamic roster from profiles (`plugins/hermes-bots/data.ts`, `useRoster` →
  `profiles.list`). There is **no fixed Carlos bot list** in the tree.
- **Cut:** the literal three-level "Suítes > Repos > Bots" page and its empty-state next step
  were not built — that is a multi-file feature (nav + pages + backend) and would blow the
  25-file budget. Reported per brief.

### 8. Ongoing work per bot — PARTIAL (reported)
- Base has "lanes by profile": the kanban board sub-groups the **Running** lane by assignee
  (`apps/desktop/src/plugins/kanban/board.tsx:382-387`, toggle at `:955`). It is now **on by
  default** (`apps/desktop/src/plugins/kanban/api.ts:87,256`), so in-progress work reads per bot.
- There is **no `/ongoing` route** in v1.0.0 (nor in PAINELBEE1). Porting a real route needs a
  backend route + plugin hook; that exceeds the 25-file cap and would touch `hermes_cli/**`,
  so it was not ported. The existing Running-by-bot panel covers the user-visible need.

## Proofs
1. Base tree exact: `git rev-parse f28252b8^{tree}` → `92b4218df357eb66aac9c2b5184ef212bf77b39c`.
2. `pnpm --dir apps/desktop build:webapp` → `✓ built`, `built .../dist-webapp/index.html`
   (node 26.12.1, pnpm 12.15.0).
3. `pnpm --dir apps/desktop typecheck` → exit 0.
4. `pnpm --dir apps/desktop lint` → `0 error(s), 0 new warning(s)`.
5. `pnpm exec vitest run src/store/shell-variant.test.ts` → 8/8 passed.
6. `grep -o "<title>[^<]*" dist-webapp/index.html` → `<title>bee.bot`.
7. `grep -n "Hermes\|Nous" src/i18n/en.ts` → only object keys; all values are "bee.bot".
8. `git diff --name-only f28252b8` → **14** files (≤25).

## Files changed (14)
```
apps/desktop/electron/main.ts
apps/desktop/index.html
apps/desktop/public/apple-touch-icon.png
apps/desktop/src/components/brand-mark.tsx
apps/desktop/src/components/onboarding/guide.tsx
apps/desktop/src/i18n/en.ts
apps/desktop/src/i18n/en_boot.ts
apps/desktop/src/i18n/en_first_run.ts
apps/desktop/src/i18n/en_onboarding.ts
apps/desktop/src/i18n/en_shared_metrics.ts
apps/desktop/src/plugins/kanban/api.ts
apps/desktop/src/store/shared-metrics.ts
apps/desktop/src/store/shell-variant.test.ts
apps/shared/src/portal-shell-flag.ts
```

## Forbidden paths
Not touched: `.github/**`, `browser-transport.ts`, `api/client.ts`, `package.json`,
`pnpm-lock.yaml`, `pyproject.toml`, `uv.lock`, `hermes_cli/**`. No DB schema/migration.
No force-push, no branch delete, no push/merge/rebase (left for the bee-run).
