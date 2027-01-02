# BOTCARD1 — cartão do bot legível em `/profiles`

## Base e commit

- BASE: `8eb6d3442a4083cf36ea1a205150bdbdbcbe3079` (`release/v0.23.5.1`)
- Branch: `front/BOTCARD1-dev-8eb6d34bf0f`
- Commit do conserto: `ec6fe65105027d4e80de7532f44ed659e2dd10d2`
- `git diff --stat` do commit do conserto:

```
 web/src/components/AttentionBadge.tsx                   |  24 ++-
 web/src/components/attentionRowStyle.contrast.test.ts   | 219 +++++++++++++++++++++
 2 files changed, 241 insertions(+), 2 deletions(-)
```

## Defeito e causa

No tema claro (`beebot`), o cartão com `data-attention="failed"`/`"waiting"` recebia como superfície
o fundo de **selo** `--bb-danger-bg` / `--bb-warning-bg` (valores escuros de `web/src/index.css:113-116`),
enquanto o texto seguia `text-midground` do tema (`#232629`): **1.05:1**. A causa exata está em
`web/src/components/AttentionBadge.tsx:39-46`, onde `attentionRowStyle` devolvia só
`{ backgroundColor: DANGER_BG }` / `{ backgroundColor: WARNING_BG }`; `WARNING_BG`/`DANGER_BG`
(`AttentionBadge.tsx:16-24`) são fundo de selo, não superfície de cartão. O rótulo `Gateway running`
(`text-success`, `ProfilesPage.tsx:1216`) ficava em **3.00:1** sobre `#3A1717`.

## Conserto

Só `web/src/components/AttentionBadge.tsx` e o teste novo. `attentionRowStyle` passou a devolver o par
do próprio tema:

- superfície: `color-mix(in srgb, var(--color-warning|--color-destructive) 4%, var(--color-card))`;
- texto: `var(--color-card-foreground)`;
- `borderColor`: `var(--color-warning)` / `var(--color-destructive)`, mantendo o sinal de cor.

`WARNING_BG`/`WARNING_FG`/`DANGER_BG`/`DANGER_FG`/`WARNING_BORDER`/`DANGER_BORDER`, o markup do
`AttentionBadge` e `ProfilesPage.tsx` não foram tocados. `attentionState` segue igual.

O teste novo `web/src/components/attentionRowStyle.contrast.test.ts` calcula contraste WCAG de verdade
(resolvedor `#RRGGBB` / `var(--x[, fallback])` / `color-mix(in srgb, A p%, B)` que lança erro no que
não entende, sem render). Lê os tokens de `web/src/index.css` com `readFileSync` e aplica os
`colorOverrides` dos temas. Observação: o clone do run não traz `kit/dashboard-themes/*.yaml`; os
valores de `beebot` e `beebot-escuro` usados como fixture são exatamente os do brief.

## Vermelho antes (código de hoje, teste escrito primeiro)

```bash
$ cd web && bunx vitest run src/components/attentionRowStyle.contrast.test.ts
 ❯ src/components/attentionRowStyle.contrast.test.ts (12 tests | 2 failed) 14ms
     × beebot (claro) failed keeps card text and gateway label AA 4ms
     × beebot (claro) waiting keeps card text and gateway label AA 1ms
 FAIL  ... > beebot (claro) failed keeps card text and gateway label AA
AssertionError: beebot (claro) failed texto: expected 1.0501128915956561 to be greater than or equal to 4.5
 FAIL  ... > beebot (claro) waiting keeps card text and gateway label AA
AssertionError: beebot (claro) waiting texto: expected 1.0128131691143578 to be greater than or equal to 4.5
 Test Files  1 failed (1)
      Tests  2 failed | 10 passed (12)
EXIT=1
```

## Verde depois

```bash
$ cd web && bunx vitest run src/components/attentionRowStyle.contrast.test.ts src/components/AttentionBadge.test.tsx
 Test Files  2 passed (2)
      Tests  21 passed (21)
EXIT=0

$ cd web && bunx tsc -b . --noEmit
TSC_EXIT=0

$ cd web && bunx eslint src/components/AttentionBadge.tsx src/components/attentionRowStyle.contrast.test.ts
✖ 2 problems (0 errors, 2 warnings)   # react-refresh/only-export-components, pré-existentes no arquivo
ESLINT_EXIT=0
```

`AttentionBadge.test.tsx` continua verde sem edição (9 testes + 12 do contraste = 21).

## Contrastes calculados pelo teste (9 casos + selos)

| tema | estado | bg | fg | texto do cartão | `text-success` (gateway) |
|---|---|---|---|---|---|
| hermes | failed | `#172424` | `#FFE6CB` | 13.26 | 9.17 |
| hermes | waiting | `#182A24` | `#FFE6CB` | 12.49 | 8.64 |
| hermes | undefined | `#041C1C` | `#FFE6CB` | 14.67 | 10.14 |
| beebot (claro) | failed | `#F4EFF0` | `#232629` | 13.36 | 4.67 |
| beebot (claro) | waiting | `#F3F1EF` | `#232629` | 13.50 | 4.72 |
| beebot (claro) | undefined | `#FFFFFF` | `#232629` | 15.21 | 5.32 |
| beebot-escuro | failed | `#2B2A2D` | `#F7F7F8` | 13.33 | 7.66 |
| beebot-escuro | waiting | `#2B2C2B` | `#F7F7F8` | 13.09 | 7.52 |
| beebot-escuro | undefined | `#16181A` | `#F7F7F8` | 16.63 | 9.55 |

Selos (inalterados nos três temas, pois `--bb-*` vêm do `:root` e nenhum tema de marca os
sobrescreve):

| selo | fg | bg | contraste |
|---|---|---|---|
| danger ("1 falhou") | `#F28B8B` | `#3A1717` | 6.72 |
| warning ("20 esperando você") | `#F2B35B` | `#33240C` | 8.13 |

## Nota

`web/dist` não entra no diff; o build é do CI / da publicação.
