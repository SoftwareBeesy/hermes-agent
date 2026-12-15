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

## FIX1 — locale alemão

Fecha o **Defeito 1 (BLOQUEANTE)** do parecer `PORTBUI1REV1` (fb-glm): o port deixou strings
visíveis do locale alemão dizendo "Hermes" (janela, boot, erros, diálogos), que a `main` já havia
rebrandado para "bee.bot". O codemod preserva `Hermes` colado a `-` (`scripts/brand-codemod.mjs:38-39`)
e as chaves rebrandadas à mão na `main` não foram portadas.

### Método

Para cada `apps/desktop/src/i18n/de*.ts`, comparei o HEAD do #84 com a `main`
(`c06b9a7901285e5ee7aceb302bd0d340ab3fcd7f`, somente leitura via `refs/bee/extra`) chave a chave.
Todo valor visível que ainda dizia `Hermes` e cujo valor na `main` dizia `bee.bot` na mesma posição
semântica recebeu o valor da `main` (texto exato). Só substituí `Hermes`→`bee.bot` dentro de valor
de string: identificadores/chaves (`updateHermes`, `sshHermesPathTitle`, `errorOpenHermesFolder`,
`historyHermes`, …) e tokens minúsculos (`~/.hermes`, `hermes model`, `hermes-agent.nousresearch.com`,
`HERMES_DESKTOP_*`) ficaram intactos. Nenhuma linha fora de `apps/desktop/src/i18n/de*` foi tocada
além deste recibo.

**Decisão de chave nova:** não houve chave `de*` com `Hermes` ausente da `main` — os 73 valores
corrigidos batem verbatim com a `main` (única diferença: o `intro` do Team Gateway, que a `main`
quebra em duas linhas; o texto é idêntico). Caso houvesse, a regra registrada seria rebrandar
`Hermes`→`bee.bot` mantendo o alemão ao redor, que é exatamente o que a substituição acima faz.

### Strings corrigidas por arquivo

| Arquivo | linhas `+…bee.bot` | linhas `-…Hermes` |
|---|---:|---:|
| `src/i18n/de.ts` | 55 | 55 |
| `src/i18n/de_boot.ts` | 8 | 8 |
| `src/i18n/de_gateway_host.ts` | 2 | 2 |
| `src/i18n/de_projects.ts` | 2 | 2 |
| `src/i18n/de_shared_metrics.ts` | 2 | 2 |
| `src/i18n/de_approval.ts` | 1 | 1 |
| `src/i18n/de_clarify.ts` | 1 | 1 |
| `src/i18n/de_error_codes.ts` | 1 | 1 |
| `src/i18n/de_plugin_update.ts` | 1 | 1 |
| **Total** | **73** | **73** |

As 55 de `de.ts` incluem os exemplos do parecer (`desktopOutOfDateTitle`, `inCatalog`,
`resetConfirm`, `sshHermesPathTitle/Desc`, `setupFailed.gateClosed`, boot/erro/update) e as demais
chaves rebrandadas pela `main`.

### Gates

```text
$ git diff 27180279c88986867b803750caac7fb60c7f1737 HEAD --name-only
apps/desktop/src/i18n/de.ts
apps/desktop/src/i18n/de_approval.ts
apps/desktop/src/i18n/de_boot.ts
apps/desktop/src/i18n/de_clarify.ts
apps/desktop/src/i18n/de_error_codes.ts
apps/desktop/src/i18n/de_gateway_host.ts
apps/desktop/src/i18n/de_plugin_update.ts
apps/desktop/src/i18n/de_projects.ts
apps/desktop/src/i18n/de_shared_metrics.ts
docs/beesy/recibos/PORTBUI1.md

$ git diff 27180279c88986867b803750caac7fb60c7f1737 HEAD -- apps/desktop/src/i18n/ \
    | grep -c '^+.*bee\.bot'
73
$ git diff 27180279c88986867b803750caac7fb60c7f1737 HEAD -- apps/desktop/src/i18n/ \
    | grep -c '^-.*Hermes'
73
```

Prova contra a `main` (agora os valores batem; o diff restante não tem `Hermes` em valor visível):

```text
$ git diff c06b9a7901285e5ee7aceb302bd0d340ab3fcd7f -- apps/desktop/src/i18n/de*.ts | grep Hermes
      startingHermesDesktop: 'bee.bot wird gestartet…'   # chave/identificador
        startingHermes: 'bee.bot wird gestartet…'        # chave/identificador (bloco webapp da main)
      startingHermesDesktop: 'bee.bot wird gestartet…'   # chave/identificador
  historyHermes: 'bee.bot',                              # chave/identificador
```

`grep -rn 'Hermes' apps/desktop/src/i18n/de*.ts` no HEAD final — sobras classificadas (todas
identificador/chave técnica, **0 valores visíveis ao usuário**):

```text
de.ts:428    updateHermes: 'bee.bot aktualisieren'                          -> chave
de.ts:461    restartHermesFailed: 'bee.bot konnte nicht neu gestartet werden' -> chave
de.ts:464    restartHermes: 'bee.bot neu starten'                           -> chave
de.ts:1444   uninstallHermes: 'bee.bot deinstallieren'                      -> chave
de.ts:1853   sshHermesPathTitle: 'bee.bot-Pfad (optional)'                  -> chave
de.ts:1854   sshHermesPathDesc: 'Vollständiger Pfad zum Remote-bee.bot-Binary…' -> chave
de.ts:1855   sshHermesPathPlaceholder: 'automatisch erkennen'              -> chave
de.ts:2845   updateHermes: 'bee.bot aktualisieren'                          -> chave
de.ts:5147   errorOpenHermesFolder: 'bee.bot-Ordner öffnen'                -> chave
de.ts:5148   errorOpenHermesFolderFailed: 'Der bee.bot-Ordner…'            -> chave
de_boot.ts:14  startingHermesDesktop: 'bee.bot wird gestartet…'             -> chave
de_boot.ts:20  restartHermes: 'bee.bot neu starten'                        -> chave
de_desktop_commands.ts:31  historyHermes: 'bee.bot'                         -> chave
```

### Testes e verificação

```text
$ pnpm -C apps/desktop run typecheck
EXIT=0

$ pnpm -C apps/desktop exec vitest run --project ui src/i18n
 Test Files  13 passed (13)
      Tests  85 passed (85)
EXIT=0

$ pnpm -C apps/desktop exec vitest run --project ui \
    src/components/boot-failure-overlay.test.tsx \
    src/app/right-sidebar/terminal/use-terminal-session.test.tsx \
    src/themes/classic-skin.test.tsx \
    src/lib/provider-setup-errors.test.ts \
    src/plugins/hermes-bots/data.identity.test.ts \
    src/plugins/hermes-bots/group-membership-persistence.test.ts \
    src/lib/find-in-page-scope.test.ts
 Test Files  7 passed (7)
      Tests  110 passed (110)
EXIT=0

$ node scripts/brand-codemod.mjs --root src --root electron --dry-run
apply=false arquivos_com_Hermes=355 arquivos_editados=0 trocas=0 mantidos=223
```

`trocas=0 editados=0` continua valendo depois da mudança: o codemod não reescreve `Hermes`
colado a `-`, então as strings agora já estão na forma final que ele deixaria.

Base do PR #84 preservada; nenhum merge/rebase de `main`/upstream neste branch.
