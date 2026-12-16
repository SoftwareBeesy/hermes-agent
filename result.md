# MODELRETRY1 — retry a model switch swallowed by a revision bump

## Result
A model (or reasoning) pick whose retained mutation was retired by a newer `session.updated`
revision is now retried exactly once when the gateway refuses it with `revision_conflict` or
`stale_generation`. Previously `retryableFence` looked only at the live mutation table, so the
retired pick fell through to the error path and the switch was lost. The picker also shows a
delayed "Switching to X…" toast so a slow switch is visible; it is dismissed as soon as the
request settles.

## Changes
- `apps/desktop/src/api/canonical-protocol.ts`: new `lastValuePick` map (owner + operation →
  latest `request_id`) written from `retainedMutation()` for `model` / `reasoning`; it is not
  cleared by `retireSupersededMutations`. `retryableFence` keeps the existing current-retained
  branch and adds the retired-but-latest branch behind the same value-op, reason
  (`revision_conflict` / `stale_generation`) and numeric-revision guard. A newer pick commits
  first, so it is not retried (existing test at `canonical-live-pick.test.ts:59` stays green).
- `apps/desktop/src/app/session/hooks/model-switch-pending.ts` (new):
  `beginModelSwitchPending(sessionId, label)` shows a persistent info notification after 250 ms
  unless the returned cleanup runs first; cleanup clears the timer and dismisses the notification.
  Refcounted per session so nested/overlapping switches share one toast.
- `apps/desktop/src/app/session/hooks/use-model-controls.ts`: starts the pending toast before
  `requestSwitch()` and ends it in `finally`; the guarded-confirm retry path gets its own
  begin/end pair around `requestSwitch(true)`.
- i18n: `desktop.modelSwitchPending` added to `en`, `de`, `es`, `fr`, `ja`, `ru`, `zh`,
  `zh-hant_chat` and the `ar` override (`...arChat.desktop` spread), plus `types.ts`;
  `node scripts/i18n-keys.mjs` regenerated `locales/_keys.desktop.json`.
- Test mocks updated for the new dependency: `use-model-controls.test.tsx` and
  `use-model-controls-stale-pick.test.tsx` i18n copies gained `modelSwitchPending`, and
  `use-model-controls-live-preset.test.tsx` now mocks `dismissNotification`.

## Red evidence (base `c06b9a79`, before the fix)
Added `pickRetriedAfterRevisionAdvance(reason)` and two tests in
`apps/desktop/src/api/canonical-live-pick.test.ts` that inject `session.updated` revision 6 and then
reject with `{ reason, revision: 6, execution_generation: 3 }`.

Command (from `apps/desktop`):
`pnpm exec vitest run --project ui src/api/canonical-live-pick.test.ts`

Output on base: `Tests 7 failed | ... 2 failed` with
`AssertionError: promise rejected "JsonRpcGatewayError: revision_conflict" instead of resolving`
and the same for `stale_generation` (test line 103).

## Green evidence (HEAD of this work)
All commands from `apps/desktop` unless noted.

- `node scripts/i18n-keys.mjs` → rc 0 (`wrote .../locales/_keys.desktop.json`)
- `pnpm exec vitest run --project ui src/api/canonical-live-pick.test.ts src/app/session/hooks/model-switch-pending.test.ts`
  → rc 0, `Test Files 2 passed (2)`, `Tests 9 passed (9)`
- `pnpm exec vitest run --project ui src/i18n/overlay-completeness.test.ts`
  → rc 0, `Test Files 1 passed (1)`, `Tests 2 passed (2)`
- `pnpm exec vitest run --project ui` on the six `use-model-controls*` suites
  (`use-model-controls`, `-stale-pick`, `-live-preset`, `-preset-fence`, `-revision-fence`,
  `-rollback-fence`) → rc 0, `Test Files 6 passed (6)`, `Tests 82 passed (82)`
- `pnpm exec tsc -p . --noEmit` → rc 0
- `pnpm exec eslint` on every touched TS/TSX source and test file → rc 0

## Decisions
- Kept the retry in `retryableFence` / `client.ts`'s single retry loop; no second retry, no loop.
- The pending toast is keyed by session and refcounted, so the `requestConfirmed` retry reuses the
  same notification instead of stacking a second one.
- `persistent: true` plus explicit dismissal: a switch that outlives the default toast TTL still
  reports progress, and settling the request always removes it.
- Added `zh-hant_chat` even though it is an overlay, because `overlay-completeness.test.ts` requires
  every desktop key there.

## Divergences
- None from the task brief.

## Declared gap
Twenty live model switches in the running desktop app were NOT executed; that is post-merge
acceptance. Automated coverage is the protocol-level red/green tests plus the hook suites above.

## Diff
`git diff --stat` (tracked): 17 files, +84 / −7, plus two new untracked files
(`model-switch-pending.ts`, `model-switch-pending.test.ts`).
