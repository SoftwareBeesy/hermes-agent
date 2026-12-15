# PORTBUI1 — recibo

Port da "cara nova" do bee.bot (BBTUI1 #79 + #82/A6SOBRAS1 + #83/CONFIRMGD1) para a linha
`release/v0.23.5.1`, sem subir a base e sem puxar módulos que só existem na `main`.

## Base / referência

- BASE: `1f67c4444d9ceee6eb7e4b9152d376a0d20d7662`
- REF:  `c06b9a7901285e5ee7aceb302bd0d340ab3fcd7f` (`refs/bee/extra`, snapshot de um commit só)
- Branch: `front/PORTBUI1-dev-1f67c44bba5`

## Diagnóstico

A release ainda pintava "Hermes" em superfície visível (wordmark de intro, boot-failure, contexto
de contribuição, árvore de panes, `<title>`, `description`), usava o logo `nous-girl` no
`BrandMark`, mostrava avatar na lista de bots e fechava os diálogos de perfil com `setTimeout`
cru (some o timer quando o diálogo desmonta → `onClose` fantasma). O REF já resolve isso, mas
traz junto um redesenho (`Wing`, CSS `.brand-wing`, novos diálogos de perfil) que não cabe nesta
linha.

## Conserto

### Codemod e marca

- `scripts/brand-codemod.mjs` (do REF): reescreve literais de string e texto JSX
  `\bHermes(?: Agent| Desktop)?\b` → `bee.bot`, **case-sensitive** e **sem tocar regex literais**.
  Tokens protegidos preservados (`@hermes/`, `HERMES_`, `~/.hermes`, `Hermes.app`, `Hermes.com`).
  Aplicação: 549 arquivos editados, 3567 trocas, `files_with_hermes` 806 → 368; dry-run final
  `trocas=0 arquivos_editados=0 mantidos=296`.
- `components/brand-mark.tsx`: import estático de `assets/brand/beebot-icon.png` (o REF não mudou
  este arquivo; adotado conforme a intenção do card, eliminando a última referência a `nous-girl`).
- `components/chat/wordmark.tsx`, `intro-copy.jsonl`, `intro-copy.test.ts`: do REF.
- `components/chat/intro.tsx`: `WORDMARK='BEE.BOT'` (const maiúscula que o codemod — case-sensitive
  — não pegava). O `<Wing>` do REF depende de CSS e pointer-pull do redesenho, **não portado**;
  a release mantém `Wordmark`.
- `lib/boot-failure.ts` / `boot-failure.test.ts`: wordmark `BEE.BOT`.
- `app/contrib/context.tsx`, `pane-shell/tree/renderer/tree-group.tsx`: `<DecodeText text="BEE.BOT" />`.
- `index.html`: `<title>bee.bot</title>`. `package.json`: `description` = "Native desktop shell for
  bee.bot."
- `plugins/hermes-bots/bot-row.tsx` + teste: do REF (lista de bots sem avatar).
- `electron/main.ts`: as trocas do codemod já batem com o REF; sem edição manual.

### Decisões de identidade (não portadas de propósito)

- `productName` continua `"Hermes"`, `appId` e `product-identity.cjs` intactos: o próprio REF os
  manteve. Eles governam `userData`, lock de instância única e continuidade de update.
- `electron-builder.config.cjs`: o diff BASE→REF é feature drift de upstream (`linuxFeed`,
  `autoUpdateFeed`, `sideloadAutoUpdateFeed`), não marca; sem edição.
- `// Nous Research` (ex.: `portal-sidebar-head.tsx`) não existe nesta release; documentado, não
  inventado. "Nous Research" remanescente (copyright, catálogo, URLs `hermes-agent.nousresearch.com`)
  não é marca de app e ficou como no REF.

### Timer dos diálogos (#83/CONFIRMGD1)

- `lib/close-after.ts` (do REF): `closeAfter` agenda o fechamento e devolve handle de cancelamento.
- `ui/confirm-dialog.tsx` e `profiles/{create,rename}-profile-dialog.tsx`: `closeAfter` + `useRef`
  + limpeza de unmount no lugar de `window.setTimeout(..., 600)`.
- Testes de "janela morta" (fake timers, `window` removido, avança 1000ms, espera `onClose` não
  chamado) adicionados a `confirm-dialog-unmount`, `create-profile-dialog`,
  `rename-profile-dialog`. Prova de vermelho: trocando `closeAfter` por `window.setTimeout` o teste
  de `confirm-dialog` falha (`onClose` chamado 1 vez); restaurado em seguida.

### Correções de expectativas que o codemod não alcança

O codemod não mexe em regex literais nem em `hermes` minúsculo; alinhei as asserções com o REF:

- `boot-failure-overlay.test.tsx`: `/bee\.bot couldn't start/i`.
- `use-terminal-session.test.tsx`: `/Signed out of bee\.bot\. .../`.
- `themes/classic-skin.test.tsx`: `/Classic bee\.bot/g`.
- `group-membership-persistence.test.ts`: `/Homelab bee\.bot/`.
- `lib/find-in-page-scope.test.ts`: fixture e query em `bee.bot`/`BEE.BOT` (era `Hermes`/`hermes`).
- `data.identity.test.ts`: `mentionNameForms('hermes')` — o alias reservado é o do perfil primário
  (`hermes`), identidade de backend, não marca.
- `provider-setup-errors.test.ts`: cópia de backend "No Hermes provider…" via `\u0065` (o regex de
  origem segue `Hermes`, que é fala do backend); idêntico ao REF.

## Aceite

### codemod (dry-run)

```
$ node scripts/brand-codemod.mjs --root src --root electron --dry-run
apply=false arquivos_com_Hermes=365 arquivos_editados=0 trocas=0 mantidos=296
```

### `pnpm run typecheck`

```
EXIT=0
```

### `pnpm run lint`

```
✖ 395 problems (0 errors, 395 warnings)
EXIT=0
```

395 avisos de estilo pré-existentes (o repo não trata warning como erro); 0 erros.

### Alvos do port (7 arquivos de correção)

```
$ pnpm exec vitest run --project ui \
    src/components/boot-failure-overlay.test.tsx \
    src/app/right-sidebar/terminal/use-terminal-session.test.tsx \
    src/themes/classic-skin.test.tsx \
    src/lib/provider-setup-errors.test.ts \
    src/plugins/hermes-bots/data.identity.test.ts \
    src/plugins/hermes-bots/group-membership-persistence.test.ts \
    src/lib/find-in-page-scope.test.ts
7 passed
```

### Suíte ui inteira

No tree portado: `17 failed | 14595 passed` (6 arquivos). Nenhuma falha é regressão do port:

- **Falham igual na BASE limpa (provado com `git stash`):** `shared-metrics-ownership` (5),
  `voice-prefs` (2), `shared-metrics-settings` (5), `prepared-submissions` (1) — todas
  localStorage/`Storage` sob Node 22 (o `engines` pede `node >= 26`; ambiente tem v22.23.5) — e
  `plugin-preview` (1) + `dead-session-prune` (1), cujos fontes/testes estão idênticos ao REF e
  falham no BASE sem qualquer mudança do port.
- **Flake sob carga, passa isolado no tree portado:** `use-keybinds-browser` (timeout 15s) —
  `5 passed (5), 14 passed (14)` quando rodados sozinhos. O baseline também não é estável
  (`boot.test`, `sync-handoff` falhavam em corrida anterior).

## Pendências / observações

- A suíte inteira não fica 100% verde neste host por causa de Node 22 vs `engines >= 26`
  (localStorage experimental) e timeouts sob paralelismo; é ambiente, não o port. Os 15 testes
  que falham na base e os flakes foram provados independentes das mudanças.
- O possessivo "bee.bot' background service" vem do codemod e existe no REF também; mantido para
  paridade, não é regressão.
