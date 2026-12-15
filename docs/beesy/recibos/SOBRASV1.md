# SOBRASV1 — recibo

Fecha o vocabulário "agent" remanescente (o produto chama cada worker de **bot**) na UI do
bee.bot Desktop, remove o card de telemetria órfão do composer, e adiciona uma camada de
vocabulário por locale + guard que trava o regresso. Não houve push/merge/rebase (runner).

## Base / referência

- BASE = HEAD: `70bc73d1d143cf04783f5a1682008b8f22785266`
- Branch: `front/SOBRASV1-dev-70bc73d529b`
- Runner: sem push/PR; commit nesta branch apenas.

## Diagnóstico (medido)

O catálogo EN já migrara para "bot"; sobraram:

- `hermes-bots` EN com português embutido: `sections.unassigned = 'Sem suíte'` (e a linha que
  o repete em `deleted`).
- `en.ts` `composer.commandDescs['/agents']` duplicava o nome do comando no texto: `… (/agents)`.
- 28 caminhos EN (lista abaixo) ainda usavam "agent" e, por herança, vazavam para locales que
  não os sobrescrevem.
- Bundles não-EN (`de/es/fr/ja/zh/zh-hant/ru/ar`) carregavam o substantivo técnico herdado do EN
  ou traduzido como agente (ex.: `Agent`, `agente`, `エージェント`, `智能体`, `代理`, `агент`, `وكيل`).
- Kanban (bundle de plugin) com "agent/agente/エージェント/代理" em EN/ja/zh/zh-hant.
- `shared-metrics/consent-strip.tsx` sem ponto de montagem em produção (card de telemetria órfão)
  e seu teste.

`@hermes/shared/i18n` resolve para `apps/shared/src/i18n.ts` (não `packages/shared`) e expõe
`TranslationOverride<T>` (deep-partial; funções/arrays atômicos) + `mergeTranslations`.
`defineLocale(o) = mergeTranslations(en, o)`.

### 28 caminhos EN migrados

`settings.plugins.installModal.{desktopOnlyNote,enableAgent}`, `settings.vault.{addDescription,
sources.lockedDesc}`, `settings.gateway.{cloudDesc,cloudNeedsSignIn,cloudAgentsTitle,
cloudLoadingAgents,cloudDiscoverFailed,cloudConnectFailed}`, `settings.toolsets.browserRealProfile
.prompt.body`, `skills.{lockHint,unlockedHint}`, `skills.plugins.{pageBlurb,empty,loadFailed}`,
`agents.{close,emptyDesc,agentsCount}`, `commandCenter.maintenance.curatorDesc`,
`messaging.relayLink.managedIntro`, `webhooks.fieldPromptPlaceholder`, `profiles.displayNameTitle`,
`composer.switchingProfileSlow`, `composer.commandDescs.{/retry,/agents,/browser}`,
`tips.items.messaging.text`.

## Conserto

### 1. Kanban (bundle de plugin)

- `src/plugins/kanban/i18n.ts`: EN 28-folhas viraram "bot" (running/review/locked/arcRunning/
  reviewChecking/introBody/evtClaimedReview/evtSpecified…). ja: `エージェント` → `ボット`; zh e
  zh-hant: `代理` → `Bot` em **todas** as folhas.
- `src/plugins/kanban/plugin.tsx:85`: descrição → `Multi-bot task board — …`.
- `pt` intocado (já dizia "bot").

> Desvio registrado: o card sugeria 6–9 strings por bundle, mas o guard (teste 3) proíbe o radical
> em **qualquer** folha do bundle; por isso troquei todas (~20 no ja/zh/zh-hant). É mais amplo que o
> hint, e é o que o próprio teste exige.

### 2. hermes-bots (português embutido)

- `src/plugins/hermes-bots/i18n.ts`: `sections.unassigned: 'Sem suíte' → 'No suite'` (l.175);
  template de `deleted` `… “Sem suíte” → … “No suite”` (l.185). `BOTS_PT_OVERLAY.pt.sections.unassigned`
  permanece `'Sem suíte'` (overlay pt-BR de propósito).
- `src/plugins/hermes-bots/user-sections-ui.tsx:41`: comentário `"Sem suíte"` → `"No suite"`.
  (`SUITE_PREFIX = 'Suíte · '` é literal de marca, fora do escopo.)

### 3. EN cosmético

- `src/i18n/en.ts`: `'/agents'` → `'Show active bots and running tasks'` (sem o `(/agents)` duplicado).

### 4. Telemetria órfã

- `git rm src/components/shared-metrics/consent-strip.tsx` e `consent-strip.test.tsx`.
- `consent-dialog.tsx`: doc-comment reescrito — o strip era o único ponto de montagem em produção,
  então o dialog está hoje sem montagem (só o teste o renderiza). Mantido porque o raio do card é de
  2 arquivos de componente; a remoção do dialog fica registrada como follow-up. `consent-dialog.test.tsx`
  **não** importa o strip (verificado) e continua verde.

### 5. Camada de vocabulário não-EN (arquivo novo)

- `src/i18n/bot-vocabulary.ts`:
  - `BOT_VOCABULARY: Partial<Record<BundledLocale, TranslationOverrides>>` — só sobrescreve chaves
    que o locale **já** sobrescrevia (chave herdada do EN continua herdando o texto EN "bot").
  - `applyBotVocabulary(locale, catalog) = override ? mergeTranslations<Translations>(catalog, override) : catalog`.
  - `AGENT_NOUN_SOURCES: Record<Locale, string>` (radicais por locale) + `collectAgentNouns(locale, value)`
    (base do guard, e reutilizável por outros testes).
- `src/i18n/catalog.ts`: os 8 locales não-EN passam por `applyBotVocabulary('xx', xx)`; `en` fica intacto.

Loanword usado + nº de chaves sobrescritas:

| locale | loanword | chaves |
|---|---|---|
| de | Bot / Bots | 28 |
| es | bot / bots | 28 |
| fr | bot / bots | 28 |
| zh | Bot | 28 |
| ja | ボット | 15 |
| zh-hant | Bot | 15 |
| ru | бот / бота / ботов (`RU_PLURAL`) | 22 |
| ar | بوت / بوتات | 14 |

(Todos os 28 caminhos são sobrescritos em de/es/fr/zh; ja/zh-hant/ru/ar sobrescrevem o subconjunto
que já localizavam. Total: 206 chaves.)

## Guard (o que trava + prova de mutação)

Arquivo novo: `src/i18n/bot-vocabulary.test.ts` (vitest, projeto `ui`). 40 testes:

1. Cada locale de `BOT_VOCABULARY`: toda folha (strings e funções com amostra) contém o loanword do
   locale e **não** casa o radical de agente do locale nem `\bagents?\b`.
2. Cada chave sobrescrita já existia localizada no catálogo do locale (não inventamos chave).
3. `applyBotVocabulary` deixa chaves não sobrescritas iguais ao catálogo do locale.
4. Catálogo resolvido (`TRANSLATIONS[locale]`): toda chave sobrescrita carrega o loanword e não o
   radical de agente.
5. Chave herdada permanece herdada (ja/zh-hant/ar: `enableAgent` igual ao catálogo local).
6. `collectAgentNouns` acusa (`de 'Agenten öffnen'`, `zh '開く 智能体'`, `ru 'Открыть агенты'`,
   `ar 'فتح الوكلاء'`) e aceita (`de 'Bots öffnen'`, `ja 'Bot を開く'`, `ru 'Открыть боты'`,
   `ar 'فتح البوتات'`).
7. EN: os 28 caminhos sem `\bagents?\b`.
8. Kanban: **nenhuma** folha de nenhum bundle (`en/ja/zh/zh-hant/pt`) casa `\bagents?\b` nem
   `エージェント|智能体|代理`.

### Prova por mutação

`de.enableAgent` revertido para `Agent-Plugin nach der Installation aktivieren`:

```
× resolved de catalog carries the bot loanword on every overlaid key
Tests  2 failed | 38 passed (40)        EXIT=1
```

Restaurado para `Bot-Plugin nach der Installation aktivieren` → `40 passed (40)`, EXIT=0.

## Provas (comando + saída + exit code, HEAD `70bc73d1d1`)

0. Ambiente: Node v22.23.5, pnpm 12.15.0, bun 1.4.4. O app pede `node >=26`.
   `pnpm install --frozen-lockfile` →
   `Error: ERR_PNPM_UNSUPPORTED_ENGINE … wanted {"node":">=26"} (current {"node":"22.23.5"})`, EXIT=1.
   Para rodar as portas no host fornecido: `pnpm install --frozen-lockfile --config.engine-strict=false`
   → `Done in 7.3s`, EXIT=0. Isso é workaround de ambiente (não commitado); não é "bateria verde".
1. Guard: `pnpm -C apps/desktop exec vitest run src/i18n/bot-vocabulary.test.ts`
   → `Test Files 1 passed (1)`, `Tests 40 passed (40)`, EXIT=0.
2. Mutação acima → EXIT=1; revertido → 40 passed, EXIT=0.
3. `pnpm -C apps/desktop typecheck` (4 tsconfigs) → EXIT=0.
4. `pnpm -C apps/desktop exec eslint` nos 9 arquivos tocados → EXIT=0 (0 problemas).
5. `pnpm -C apps/desktop exec vitest run src/i18n` → `15 files`, `136 passed`, EXIT=0.
6. `pnpm -C apps/desktop exec vitest run src/plugins/kanban` → `13 files`, `109 passed`, EXIT=0.
7. `pnpm -C apps/desktop exec vitest run src/plugins/hermes-bots` → `162 files`, `1620 passed`, EXIT=0.
8. `pnpm -C apps/desktop exec vitest run src/components/shared-metrics/consent-dialog.test.tsx`
   → `2 passed`, EXIT=0.
9. `grep -rn "consent-strip" src electron` → 0 referências.

## Resíduo / fora de escopo (de propósito)

- `SUITE_PREFIX = 'Suíte · '` (literal de marca) e o overlay pt-BR `'Sem suíte'` não mudam.
- `consent-dialog.tsx` segue existindo sem ponto de montagem; remoção do dialog é follow-up.
- Kanban foi além do hint de 6–9 strings/bundle (necessário para o guard); registrado acima.
- Não rodei `pnpm run build` nem a suíte e2e (fica com o coordenador).
- Strings de marca/produto com "Hermes" e caminhos de código que usam `agent` como termo técnico
  interno (nomes de módulo/RPC) não foram tocados.
