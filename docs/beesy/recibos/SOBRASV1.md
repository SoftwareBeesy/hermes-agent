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

0. Ambiente (refeito no SOBRASV2): Node `v26.12.1` e pnpm `12.15.0` da toolchain pinada do host
   (`/srv/bee-data/dev/tools/`), **sem** workaround de `engine-strict`.
   `pnpm install --frozen-lockfile` (root) → `Done in 15.1s`, EXIT=0. A bateria do card (guard,
   suíte de i18n/kanban/hermes-bots, typecheck e eslint) foi refeita sob essa toolchain — medidas em
   `## SOBRASV2`.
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

## SOBRASV2

Conserta duas fraquezas da guarda do SOBRASV1. Escopo: só `bot-vocabulary.test.ts` e este recibo
(`git show --stat` = 2 arquivos; nenhum catálogo/tradução tocado).

### (a) Defeito medido

- **Asserção vacuosa (teste 2).** `'%s only overrides keys its catalog already owns'` comparava uma
  string-mensagem com o valor do catálogo:
  `expect(`${locale}.${path} …`).not.toEqual(source)` — nunca falha, o teste não morde. Pior: o
  `source` vinha do catálogo **mesclado** (`ar = defineLocale(arOverrides)`), então uma chave apenas
  herdada do EN aparecia "definida"; o teste não distinguia chave própria de herdada.
- **Sem guarda do rótulo.** `sections.unassigned` do EN podia voltar a "Sem suíte" sem nenhum teste
  vermelho: não havia guarda contra o literal PT no bundle EN.

### (b) Correções

1. Teste 2 agora lê a **camada própria** de cada locale (`arOverrides`, `deOverrides`, …), não o
   catálogo mesclado, e usa asserções que falham de verdade:
   ```ts
   expect(source, `${locale}: ${path} must already be localized`).not.toBeUndefined()
   expect(overlaid, `${locale}: ${path} must actually change the locale value`).not.toBe(source)
   ```
2. Nova guarda `describe('hermes-bots EN bundle')`: varre `strings(BOTS_LOCALES.en)`, proíbe
   `/suíte/i` e fixa `sections.unassigned === 'No suite'`. `BOTS_PT_OVERLAY` fica fora da guarda.

### (c) Prova de mutação (literal)

A — `BOT_VOCABULARY.ar` + `webhooks: { fieldPromptPlaceholder: 'x' }` (chave que o `ar` só herda do EN):

```
× ar overrides speak its own bot loanword and no agent noun
× ar only overrides keys its catalog already owns
× resolved ar catalog carries the bot loanword on every overlaid key
AssertionError: ar: webhooks.fieldPromptPlaceholder must already be localized: expected undefined not to be undefined
Tests  3 failed | 38 passed (41)        EXIT=1
```

Revertido → `Tests 41 passed (41)`, EXIT=0.

B — EN `sections.unassigned` de volta para `'Sem suíte'`:

```
× carries no Portuguese leftover label
AssertionError: expected 'Sem suíte' not to match /suíte/i
Tests  1 failed | 40 passed (41)        EXIT=1
```

Revertido → `Tests 41 passed (41)`, EXIT=0.

### (d) Portas (Node 26 pinado, sem workaround)

`node -v` → `v26.12.1`; `pnpm --version` → `12.15.0`.
`pnpm install --frozen-lockfile` (root, sem `engine-strict=false`) → `Done in 15.1s`, EXIT=0.

| porta | saída | EXIT |
|---|---|---|
| `vitest run src/i18n/bot-vocabulary.test.ts` | `Test Files 1 passed (1)`, `Tests 41 passed (41)` | 0 |
| `vitest run src/i18n src/plugins/kanban src/plugins/hermes-bots` | `Test Files 190 passed (190)`, `Tests 1866 passed (1866)` | 0 |
| `pnpm -C apps/desktop run typecheck` | 4 tsconfigs, sem erro | 0 |
| `eslint` nos 9 arquivos do card | 0 problemas | 0 |

### (e) HEAD

HEAD durante as provas (mudanças no working tree): `61c31e0207e7f8fe3db330b804cc82325aaa2b45`,
empilhado sobre `front/SOBRASV1-dev-70bc73d529b`. O commit desta rodada é o HEAD reportado no
relatório final do runner.

### Resíduo observado (fora do escopo rígido)

`strings(BOTS_LOCALES.en)` ainda mostra `bot.chatEmpty = 'Diga algo para começar'` (português
herdado da cópia pt-BR). A guarda pedida cobre só o rótulo `/suíte/i`, e `plugins/hermes-bots/i18n.ts`
está fora do escopo deste item — registrado aqui, não corrigido.

## SOBRASV3

Fecha o resíduo registrado no SOBRASV2: o bundle EN de
`apps/desktop/src/plugins/hermes-bots/i18n.ts` ainda tinha, na linha 237,
`bot.chatEmpty: 'Diga algo para começar'` — português visível para quem roda o app em inglês
(`chat-empty.tsx:109` renderiza `b.bot.chatEmpty`). O overlay pt-BR em `~1781` era cópia redundante
do EN, sem traduzir nada. `grep -rn "Diga algo" apps/desktop/src` encontrou só as duas linhas do
i18n; nenhum teste/snapshot citava a string esperando no EN.

### Correções

1. EN `bot.chatEmpty` → `'Say something to get started'` (comentário da linha atualizado);
   `BOTS_PT_OVERLAY.pt.bot.chatEmpty` continua `'Diga algo para começar'` (agora tradução de
   verdade). `sections.unassigned` (EN `'No suite'`, pt `'Sem suíte'`) não foi tocado.
2. Em `apps/desktop/src/i18n/bot-vocabulary.test.ts`: o bloco `describe('hermes-bots EN bundle')`
   agora proíbe `/suíte/i` e `/[ãõçáéíóúâêô]/i` em todo `strings(enBots)`, fixa
   `bot.chatEmpty === 'Say something to get started'`, e um teste novo (com `leafPaths()`, import
   de `BOTS_PT_OVERLAY`) exige que cada folha do overlay pt-BR difira do EN (não seja no-op).

### Prova de mutação (literal)

M1 — EN `bot.chatEmpty` de volta para `'Diga algo para começar'`:

```
× carries no Portuguese leftover label
AssertionError: expected 'Diga algo para começar' not to match /[ãõçáéíóúâêô]/i
× has a pt-BR overlay that translates every leaf instead of copying EN
AssertionError: pt overlay bot.chatEmpty must translate, not copy EN: expected 'Diga algo para começar' not to be 'Diga algo para começar'
Tests  2 failed | 40 passed (42)        EXIT=1
```

Revertido → `Tests 42 passed (42)`, EXIT=0.

M2 — EN `sections.unassigned` para `'Sem suíte'`:

```
× carries no Portuguese leftover label
AssertionError: expected 'Sem suíte' not to match /suíte/i
× has a pt-BR overlay that translates every leaf instead of copying EN
AssertionError: pt overlay sections.unassigned must translate, not copy EN: expected 'Sem suíte' not to be 'Sem suíte'
Tests  2 failed | 40 passed (42)        EXIT=1
```

Revertido → `Tests 42 passed (42)`, EXIT=0.

M3 — `BOTS_PT_OVERLAY.pt.bot.chatEmpty` igual ao EN novo (`'Say something to get started'`):

```
× has a pt-BR overlay that translates every leaf instead of copying EN
AssertionError: pt overlay bot.chatEmpty must translate, not copy EN: expected 'Say something to get started' not to be 'Say something to get started'
Tests  1 failed | 41 passed (42)        EXIT=1
```

Revertido → `Tests 42 passed (42)`, EXIT=0.

### Portas (Node 26 pinado, sem workaround)

`node -v` → `v26.12.1`; `pnpm --version` → `12.15.0`.
`pnpm install --frozen-lockfile` (root, sem `engine-strict=false`) → `Done in 10.4s`, EXIT=0.

| porta | saída | EXIT |
|---|---|---|
| `vitest run src/i18n/bot-vocabulary.test.ts` | `Test Files 1 passed (1)`, `Tests 42 passed (42)` | 0 |
| `vitest run src/i18n src/plugins/kanban src/plugins/hermes-bots` | `Test Files 190 passed (190)`, `Tests 1867 passed (1867)` | 0 |
| `pnpm -C apps/desktop run typecheck` | 4 tsconfigs, sem erro | 0 |
| `eslint src/plugins/hermes-bots/i18n.ts src/i18n/bot-vocabulary.test.ts` | 0 problemas | 0 |

### HEAD

Base do run: `059dc5a6dab11899bb15da14e8a646c85c29505a` (head do SOBRASV2, branch
`front/SOBRASV2-dev-61c31e0906c`). O commit desta rodada é o HEAD reportado no relatório final do
runner.

## SOBRASV4

Fecha o resíduo "agent" apontado na revisão do SOBRASVREV (R1 ~72 strings/15 famílias, R2 bundle
CJK de `hermes-bots`, R3 8 resíduos EN, R4 2 literais no plugin) e troca o guard de vocabulário
por uma varredura independente dos catálogos resolvidos, com `KEEPS` adjudicado e sem entradas
mortas. Sem push/merge/rebase (runner).

### (a) Defeito medido

- **R1** — EN já dizia "bot", mas 8 locales ainda exibiam o substantivo "agent" nos mesmos
  caminhos (herança do catálogo EN antigo + strings próprias): `statusStack`, `shell.statusbar`,
  `keybinds.actions['nav.agents']`, `composer.commandDescs['/version'|'/browser'|'/agents']`,
  `tips.items.messaging.text`, `settings.pluginPages.agentSettings`,
  `settings.plugins.installModal.{partialInstall,agentLabel,agentSuccess,agentFailed}`,
  `skills.plugins.{agentTitle,agentBlurb,pageBlurb,empty,loadFailed,halfAgent,halfAgentIn,kindAgent,kindBoth}`,
  `agents.moreAgents`, `settings.gateway.{cloudSignedInDesc,cloudNoAgents}`, `install.settingUpTitle` (ar).
- **R2** — `plugins/hermes-bots/i18n.ts` (ja/zh/zh-hant) usava エージェント / 智能体 / 智慧代理 e
  `agent-messaging` em `editor.*`, `nameTaken*`, `remoteHint`, `avatar.describeHint`.
- **R3** — `en.ts`/`en_catalog.ts` ainda diziam "agent" em 8 pontos (Agent settings, Agent plugin,
  install success/failure, Agent plugins title/blurb, +N more agents, catálogo "other agencies").
- **R4** — dois literais EN em `plugin.tsx:117` e `create-dialog.tsx:180`.

### (b) Correções

- **R3** — `en.ts`: `settings.pluginPages.agentSettings`→`Bot settings`;
  `settings.plugins.installModal.agentLabel`→`Bot plugin`, `agentSuccess`→`Bot plugin ${name}
  installed`, `agentFailed`→`Bot plugin install failed`; `skills.plugins.agentTitle`→`Bot
  plugins`, `agentBlurb`→"Extend the bot…"; `agents.moreAgents`→`+${count} more bots`.
  `en_catalog.ts`: blurb de `toolsets.themes.connect`→`Accounts, other bots, …`.
- **R4** — `plugin.tsx`: "Bot Mode — a one-chat-per-bot roster…"; `create-dialog.tsx`: `Draft
  bot "${draft}" discarded`.
- **R2** — `hermes-bots/i18n.ts`: 36 linhas trocadas para ボット / 机器人 / 機器人;
  `agent-messaging`→`bot-messaging`. `grep -nE "エージェント|智能体|智慧代理|agent-messaging"` → 0.
- **R1** — `bot-vocabulary.ts`: overlay `BOT_VOCABULARY` estendido para os 8 locales. Cada chave
  só existe se aquele locale já a sobrescrevia (invariante testada); locales que não sobrescrevem
  herdam EN já limpo.

### (c) Guard: varredura independente + KEEPS

`bot-vocabulary.test.ts` passou a:
- andar o EN por **arrays de chave** (não por path pontuado — `fieldDescriptions` é
  `Record<string,string>` com chaves literais `'browser.useRealProfile'`, e há
  `keybinds.actions['nav.agents']`, `commandDescs['/version']`);
- para cada folha EN que contém `\bbots?\b`, ler o **catálogo resolvido** de cada locale (incluindo
  `en`) pelo mesmo array e acusar qualquer substantivo de agente (`collectAgentNouns`);
- falhar se um `KEEP` não for exercitado (entrada morta) e se um caminho não listado violar.

`KEEPS` (16, adjudicados em §4 da revisão; nenhum é escape para drift):

| caminho | por que o substantivo não é o worker |
|---|---|
| `messaging.relayLink.intro` | "shared bee.bot bot", depois "your agent" (dono da conta) |
| `messaging.relayLink.linked` | "Message the bot to talk to your agent" |
| `settings.backup.intro` | "this agent" é o próprio perfil levado ao bee.bot Cloud |
| `settings.backup.transferHelp` | destino de transferência "bee.bot Cloud agent" |
| `settings.connections.cloudAddHint` | "discovers your agents" = instâncias, não workers |
| `settings.connections.headersDesc` | `代理` de proxy de rede, não o substantivo |
| `settings.fieldDescriptions['browser.useRealProfile']` | "the agent opens…" = runtime |
| `settings.gateway.intro` | prosa de conexão; `代理` proxy-like |
| `settings.gateway.sshErrAuth` | `ssh-agent` é o programa SSH |
| `settings.gateway.sshErrNotInstalled` | URL `hermes-agent.nousresearch.com` |
| `settings.model.subagents.routing.blockedDetail` | `subagent` = delegação |
| `settings.model.subagents.routing.blockedNotLoaded` | `Subagents` = modelo Advanced Delegation |
| `settings.uninstallSection.options.full.consequence` | remove "the bee.bot agent" (runtime) |
| `settings.uninstallSection.options.gui.description` | mantém "the bee.bot agent" (runtime) |
| `settings.uninstallSection.options.lite.consequence` | remove "the bee.bot agent" |
| `settings.uninstallSection.options.lite.description` | mantém "the bee.bot agent" |

### (d) Prova de mutação (literal)

M1 — locale drift: `bot-vocabulary.ts` `de.statusStack.agents` `'Bots'`→`'Agenten'`:

```
× de overrides speak its own bot loanword and no agent noun
× resolved de catalog carries the bot loanword on every overlaid key
× carries no agent noun on any bot-facing English path
Tests  3 failed | 57 passed (60)        EXIT=1
```

Revertido → `Tests 60 passed (60)`, EXIT=0.

M2 — regressão EN/R3: `en.ts` `installModal.agentLabel` `'Bot plugin'`→`'Agent plugin'`:

```
× settings.plugins.installModal.agentLabel names bots, never an agent
Tests  1 failed | 59 passed (60)        EXIT=1
```

Revertido → `Tests 60 passed (60)`, EXIT=0.

M3 — `KEEPS` load-bearing: removida a entrada `settings.gateway.sshErrAuth`:

```
× carries no agent noun on any bot-facing English path
AssertionError: en/de/fr · settings.gateway.sshErrAuth: … ssh-agent …
Tests  1 failed | 59 passed (60)        EXIT=1
```

Revertido → `Tests 60 passed (60)`, EXIT=0.

### (e) Portas (Node 26 pinado, sem workaround)

`node -v` → `v26.12.1`; `pnpm --version` → `12.15.0`.
`pnpm install --frozen-lockfile` (root, sem `engine-strict=false`) → EXIT=0.

| porta | saída | EXIT |
|---|---|---|
| `vitest run src/i18n/bot-vocabulary.test.ts` | `Test Files 1 passed (1)`, `Tests 60 passed (60)` | 0 |
| `vitest run src/i18n src/plugins/hermes-bots src/plugins/kanban` | `Test Files 190 passed (190)`, `Tests 1885 passed (1885)` | 0 |
| `pnpm -C apps/desktop run typecheck` | 4 tsconfigs, sem erro | 0 |
| `eslint` nos 7 arquivos tocados | 0 problemas | 0 |

### (f) HEAD

Base do run: `45c699b7762ad1f92a1f32d1dc2f752778b3c8fd` (merge do SOBRASV2), branch
`front/SOBRASV4-dev-45c699baaf3`. O commit desta rodada é o HEAD reportado no relatório final do
runner.
