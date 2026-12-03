# Resultado — Pinned first no roster de Bots

## Objetivo

Bots fixados passam a ter um bloco próprio, colapsável, acima das seções de suite/repo/outras, sem duplicação e sem virar alvo de drop. Ao arrastar um bot fixado para uma seção nomeada ou Unassigned, o bot também é desfixado de forma persistente.

## Ordem implementada

1. Pinned (derivado de `pinned: true`)
2. `suite-*`
3. `repo-*`
4. outras seções nomeadas
5. Unassigned (`null`)

Dentro de cada faixa a ordem recebida é preservada (sort estável). Grupos nunca entram em Pinned. Sem o novo predicado, `groupRowsBySection` mantém exatamente o comportamento histórico de 4 argumentos.

## Antes / depois (3 linhas)

- Antes: bot fixado continuava dentro da sua seção; não havia bloco Pinned no topo.
- Antes: a ordem das seções seguia apenas `$botSections`, com Unassigned no fim.
- Depois: Pinned → suites → repos → outras → Unassigned; ao soltar um fixado numa seção/Unassigned, grava `pinned: false` antes de mover.

## Arquivos alterados

- `apps/desktop/src/plugins/hermes-bots/user-sections.ts`
- `apps/desktop/src/plugins/hermes-bots/roster-pane-sections.tsx`
- `apps/desktop/src/plugins/hermes-bots/user-sections.pinned.test.ts` (novo, 8 testes)

## Verificação

Comando:

```bash
cd apps/desktop && pnpm vitest run src/plugins/hermes-bots/user-sections
```

Saída (exit `0`):

```text
 Test Files  4 passed (4)
      Tests  22 passed (22)
```

Comando:

```bash
cd apps/desktop && pnpm exec tsc -p . --noEmit
```

Saída (exit `0`, sem erros).

Regressão dos chamadores de 4 argumentos e do render de gateway:

```bash
cd apps/desktop && pnpm vitest run src/plugins/hermes-bots/roster-gateway-rooms-derivation.test.ts src/plugins/hermes-bots/roster-pane-gateway-rooms.test.tsx
```

Saída (exit `0`): `2 passed (2)` arquivos, `3 passed (3)` testes.

## Evidências git

- `git log -1 --format=%H`: `419383eed43328035b949d61119e0ce374ce36da`
- `git diff --name-only 4ca1d3b7596d75d325c14b031b00f17092dfce23 HEAD`:
  - `apps/desktop/src/plugins/hermes-bots/roster-pane-sections.tsx`
  - `apps/desktop/src/plugins/hermes-bots/user-sections.pinned.test.ts`
  - `apps/desktop/src/plugins/hermes-bots/user-sections.ts`
- `git diff --stat 4ca1d3b7596d75d325c14b031b00f17092dfce23 HEAD`:
  - `3 files changed, 260 insertions(+), 9 deletions(-)`

Commit: `feat(hermes-bots): pinned bots get their own section above suites and repos`

## Observação de ambiente

O ambiente tem Node `v22.23.5` e pnpm `12.23.0`, enquanto o repositório pede Node `>=26` e pnpm `12.15.0`. O `pnpm install` normal falha no `preinstall`; a instalação foi feita com `--config.engine-strict=false --ignore-scripts`, suficiente para Vitest e `tsc` passarem.
