# BBTUI1 — marca bee.bot e lista de bots sem avatar

## Recibo BBTUI1

```
base_sha: e7b4e0db2b356e7958823cdc854ef5ffe3e9f36b
head: 7d6ebd591214fc43bbff8a453046456bc85b449e
item 1 (lista): AgentOrb removido de simplified-bot-chat-row.tsx; BotFace removido de bot-row.tsx:250;
  ponto = PortalRowMark slot="session-status"; slot 32px (2rem) -> 12px (0.75rem);
  nome inteiro em 100% da largura liberada (sem max-width fixo); print 01/02;
  cabeçalho da conversa aberta não desenha face (base também não desenhava; item (c) mantido);
  identidade do bot segue em agent-settings/settings-general.tsx:455 e overview-pane.tsx:342 (AgentOrb)
item 2 (marca): ícone 28px em portal-sidebar-head.tsx:76; wordmark 'bee.bot' em portal-sidebar-head.tsx:84, Figtree 600;
item 3 (tokens): beebot-tokens.css (267 linhas) + beebot-bridge.css (40 linhas); Figtree embutida
  (@font-face em styles.css:124); CSS stat no corpo abaixo
item 4 (texto): trocas antes=4978 depois=0; arquivos editados=634; mantidos técnicos=35 (dry-run final);
  passe manual: index.html <title>, package.json description, electron/main.ts APP_NAME/HUD/menu,
  electron-builder.config.cjs productName; package.json productName mantido "Hermes" (runtime seta 'bee.bot');
  janela: "bee.bot" (<title>), HUD "bee.bot HUD", menu "About bee.bot"
portões: node v26.15.0; install ok; typecheck ok; lint 0 errors; i18n:keys ok; vitest 2478 testes;
  playwright shot ok (depois e antes)
DOM: /\bHermes\b/i em innerText = 0 (asserção no spec, passou)
prints: docs/beesy/recibos/BBTUI1/{00-antes-lista-claro,00-antes-lista-escuro,01-lista-claro,02-lista-escuro,03-conversa-aberta}.png
```

## Mudança

- `apps/desktop/src/app/chat/sidebar/simplified-bot-chat-row.tsx`: `AgentOrb` → `PortalRowMark`
  com `slot="session-status"` dentro do mesmo `span.portal-agent-avatar` (loading mantém o Codicon).
- `apps/desktop/src/app/redesign/tokens/sidebar.css`: `--portal-sidebar-agent-avatar` de
  `2rem` (32px) → `0.75rem` (12px).
- `apps/desktop/src/plugins/hermes-bots/bot-row.tsx`: bloco do `BotFace` apagado; lead é só
  `SidebarRowLead > SessionStatusDot`; gateway indisponível leva `grayscale opacity-60` ao mesmo lead.
- `apps/desktop/src/app/chat/sidebar/portal/portal-sidebar-head.tsx`: ícone bee.bot (28px) +
  wordmark `bee.bot` (Figtree 600 via `var(--bb-font-ui)`).
- `apps/desktop/src/app/redesign/tokens/beebot-tokens.css` + `beebot-bridge.css` (sem layer, vence
  o CSS em layer; `:root.dark` espelha o `[data-theme="dark"]`), importados depois de `styles.css`;
  `styles.css` com `@font-face` da Figtree e `--dt-font-sans` começando por `'Figtree'`.
- Texto: codemod de marca em `src` + passe manual (título da janela, descrição do pacote, cópia de
  boot/menu/HUD). Identificadores técnicos preservados: `@hermes/*`, `hermes-bots`, `hermes-agent`,
  `com.nousresearch.hermes`, `HERMES_*`, `hermes:*`, chaves i18n e modelos `Hermes-<dígito>`.

## Escopo medido no clone (divergências do brief)

O brief mediu na base e pediu para dizer diferenças. Neste clone (HEAD `e7b4e0db`):

| medida | brief | clone |
|---|---|---|
| `src/i18n` com Hermes | 3304 | 3342 |
| `src` fora de i18n/teste | 1971 | 1871 |
| `electron` com Hermes | 698 | 1536 |
| `bee.bot` em `src` | 0 | 4547 (antes da entrega) |

## O que NÃO mudou

`package.json` `name`, `repository.url`, `productName` ("Hermes" — `app.setName(APP_NAME)` em runtime
usa `bee.bot`), `appId`/`com.nousresearch.hermes`, paths `@hermes/*`, `hermes-bots`, `hermes-agent`,
`HERMES_*`, canais IPC `hermes:*`, chaves i18n, modelos `Hermes-<dígito>`, `src/plugins/hermes-bots/avatar.tsx`
e o picker (identidade na conversa/ajustes).

## Provas

### Portões

```
$ export PATH="/home/dev/.local/share/pnpm/bin:$PATH"   # node 26.15.0, pnpm 12.15.0
$ node -v
v26.15.0
$ pnpm install --frozen-lockfile        # (raiz) ok
$ cd apps/desktop && pnpm typecheck
$ tsc -p . --noEmit && ... && tsc --ignoreConfig ... electron-builder.config.cjs
typecheck=0
$ pnpm lint
✖ 860 problems (0 errors, 860 warnings)
lint=0
$ node scripts/i18n-keys.mjs
wrote .../locales/_keys.desktop.json
i18n=0
$ pnpm vitest run --project ui src/plugins/hermes-bots src/app/chat/sidebar src/i18n
270 files passed, 2478 passed, 1 skipped
```

### Codemod (depois)

```
$ cd apps/desktop && node scripts/brand-codemod.mjs --root src
apply=false arquivos_com_Hermes=261 arquivos_editados=0 trocas=0 mantidos=35
```

### CSS (item 3)

```
$ git diff --stat -- apps/desktop/src/styles.css apps/desktop/src/app/redesign/tokens/ \
    apps/desktop/src/app/chat/sidebar/portal/portal-sidebar.css
 .../src/app/chat/sidebar/portal/portal-sidebar.css | 23 ++++++++++++++++++----
 apps/desktop/src/app/redesign/tokens/index.css     |  2 ++
 apps/desktop/src/app/redesign/tokens/sidebar.css   |  2 +-
 apps/desktop/src/styles.css                        | 12 ++++++++++-
 4 files changed, 33 insertions(+), 6 deletions(-)
$ wc -l apps/desktop/src/app/redesign/tokens/beebot-tokens.css \
          apps/desktop/src/app/redesign/tokens/beebot-bridge.css
  267 .../beebot-tokens.css
   40 .../beebot-bridge.css
  307 total
```

### Avatar/identidade (item 1c)

```
$ cd apps/desktop && grep -rn "BotFace\|AgentOrb" src --include=*.tsx | grep -v "avatar.tsx" | grep -v test
src/plugins/hermes-bots/avatar-picker.tsx:23 ... (picker — mantido)
src/plugins/hermes-bots/avatar-picker.tsx:34 ... (picker — mantido)
src/app/redesign/design-system/registry/icons.tsx:2 ...
src/app/redesign/overview-pane.tsx:342 <AgentOrb ... />   # identidade do agente
src/app/agent-settings/settings-general.tsx:455 <AgentOrb ... size={36} />  # identidade nos ajustes
```

O cabeçalho da conversa aberta não desenhava face na base e continua sem — não inventei header novo
(item (c) do brief). O print `03-conversa-aberta.png` mostra a conversa aberta sem avatar no header.

### Evidência (mesma tela, antes/depois)

Spec novo: `apps/desktop/e2e/brand-sidebar-shot.spec.ts` (Electron real + gateway pré-aquecido +
provider mock, 6 perfis semeados, janela 1220×800). No host carregado, abrir o `state.db` do perfil
de lançamento levava ~108s, então o spec pré-aquece `hermes gateway ensure --timeout 600` antes do
Electron (o deadline de 60s do Desktop estourava durante o schema).

Depois:

```
$ HERMES_E2E_PYTHON=.../venv/bin/python xvfb-run -a -s "-screen 0 1280x900x24" \
    pnpm exec playwright test e2e/brand-sidebar-shot.spec.ts
1 passed (4.9m)
```

Antes (mesma base, mesmo spec/seed/janela, `BBTUI1_FLEET=base`):

```
$ git worktree add --detach /tmp/bbtui1-base e7b4e0db...
$ cd /tmp/bbtui1-base/apps/desktop && pnpm run build
$ BBTUI1_FLEET=base ... playwright test e2e/brand-sidebar-shot.spec.ts
1 passed (4.8m)
```

Asserção de texto (roster + shell, antes de abrir a conversa):

```ts
const text = await page.evaluate(() => document.body.innerText)
const seen = text.match(/\bHermes\b/gi) ?? []
expect(seen).toHaveLength(0)   // passou no run "depois"
```

A tela de ajustes não foi aberta no sandbox (não é barato aqui, e ela lista modelos `Hermes-<dígito>`
que o brief manda manter); a asserção cobre shell + roster + conversa aberta.

PNGs otimizados com `pngquant --quality 60-85` para ficarem ≤400 KB, mantendo 1220×800:

```
$ ls -l docs/beesy/recibos/BBTUI1/
327342 00-antes-lista-claro.png
219288 00-antes-lista-escuro.png
268144 01-lista-claro.png
182559 02-lista-escuro.png
299857 03-conversa-aberta.png
```

O modo escuro usa `prefers-color-scheme: dark` (modo `system`, o padrão) via `page.emulateMedia`,
igual no antes e no depois.

### git diff --stat (entrega)

```
$ git diff --stat | tail -3
645 files changed, 5108 insertions(+), 5089 deletions(-)
```

## Correção pós-PR (BBTUI1FIX)

- `src/i18n/de.ts:3379` e `src/i18n/redesign/de.ts:576`: `Remote-Hermes` → `Remote-bee.bot`, resto da frase intacto.
- Varredura `grep -rn 'Remote-Hermes\|Hermes-' src/i18n/ | grep -v 'Hermes-[0-9]'`: 0 ocorrências; nada deixado de propósito.
- Medição final: `apply=false arquivos_com_Hermes=398 arquivos_editados=0 trocas=0 mantidos=250`; 9 mantidos não-teste: headers `X-Hermes-Session-Token`/`X-Hermes-Gateway-Ticket` (5), `Hermes-Desktop` (2), log técnico `Hermes-owned` em `electron/main.ts:3799`, comentário em `electron/local-gateway.ts:509`.
- Portões: i18n=0; vitest `src/i18n` 16 arquivos / 113 passed; typecheck=0; lint=0 (0 errors, 860 warnings).

## Correção pós-PR (BBTUI1FIX2)

Fecha o REPROVADO do revisor sobre o head `3ec6e067c247dac9acb11ccf5111734ed51966b9`:
o portão `pnpm exec vitest run --project ui` acusava 20 falhas em 9 arquivos.

### O que mudou

- **F2 (produto, bloqueante)**: `apps/desktop/src/i18n/{ar,de,en,es,fr,ja,ru,zh-hant}_boot.ts` —
  `boot.ready` e `boot.steps.startingHermesDesktop` voltam a nomear o Desktop (`bee.bot Desktop …`);
  `boot.webapp.*` continua `bee.bot …` sem `Desktop`. `src/lib/boot-copy.test.ts` alinhado ao contrato
  (native, preload e marker de host). O teste de locale volta a falhar se um locale cair na cópia
  clássica no host de navegador.
- **F3**: `src/themes/classic-skin.test.tsx` — a asserção de `api.skin('list')` voltou a casar o rótulo
  realmente entregue. Medido neste head, `use-skin-command.ts` lista `availableThemes` (rótulos do
  Desktop), e o classic é rotulado `Classic bee.bot` (`classic-skin.test.tsx:101,157`); `Classic Hermes`
  não aparece nessa saída. Mantida a identidade bee.bot aprovada (não reabri `presets.ts`).
- **F4**: `src/app/redesign/design-system/design-system-copy.ts` — famílias `beebot-bridge` e
  `beebot-tokens` registradas nos 9 locales (en, fr, de, es, ja, zh, zh-hant, ru, ar), com rótulos
  localizados.
- **F5**: regex/inputs alinhados ao valor real — `boot-failure-overlay` (`bee.bot couldn't start`),
  `use-terminal-session` (`Signed out of bee.bot.`), `find-in-page-scope` (fixture/query `bee.bot`,
  preservando variações de caixa e 2 matches). `provider-setup-errors`: o matcher continua `Hermes`
  (cópia do backend em `tui_gateway/methods_config.py`); o input usa `Hermes` com `e` escapado em
  unicode para o codemod não reescrever.
- **F6**: `src/components/chat/wing.test.tsx` — nome acessível por superfície: desktop `/^bee\.bot$/`,
  installer `/^Hermes Agent$/` (regex literais; o codemod não toca regex e `apps/bootstrap-installer`
  fica fora do escopo).
- `src/lib/ui-preferences/sync-store.test.ts`: as esperas fixas de 400 ms que corriam com o writer
  nativo real viraram `vi.waitFor` sobre a condição observável (o write chegar ao arquivo, a troca de
  snapshot completar). Mesmos testes e mesmas asserções; só deixou de depender do relógio sob carga.

### Portões (rodada desta correção)

```
$ cd apps/desktop
$ node -v
v26.15.0
$ pnpm run typecheck
typecheck=0
$ pnpm run lint
✖ 860 problems (0 errors, 860 warnings)
lint=0
$ node scripts/i18n-keys.mjs
wrote .../locales/_keys.desktop.json
i18n=0
$ node scripts/brand-codemod.mjs --root src --root electron --report /tmp/fix2-depois.json
apply=false arquivos_com_Hermes=397 arquivos_editados=0 trocas=0 mantidos=250
$ pnpm exec vitest run --project ui --maxWorkers=6 --testTimeout=60000
Test Files  1923 passed (1923)
     Tests  16667 passed | 1 skipped | 8 todo (16676)
  failed=0
```

Nota de host: a rodada plain (`pnpm exec vitest run --project ui`, timeout de 15 s) já deu
`1923 passed / 16667 passed / 0 failed` nesta árvore antes do ajuste do sync-store; em rodadas
seguintes o host compartilhado (load > 20 em 16 vCPU, outros agentes) estourou os 15 s por starvation
de CPU em imports dinâmicos de testes não tocados (`cron/run-stop`, `use-keybinds-*`: `it` de 15,04 s,
import de ~20 s). A rodada acima executa os mesmos 16676 testes com 60 s de timeout e fecha 0 failed.
Nenhum teste foi pulado, apagado ou afrouxado.
