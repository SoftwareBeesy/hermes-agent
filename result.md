# Resultado — marca bee.bot no desktop 1.1.2

Porte das correções de marca/vocabulário das refs A (`278c487e`) e C (`c40316a5`) para a
base 1.1.2 (`7bb5d201`), via merge 3-vias dos 140 caminhos do manifesto
(`apps/desktop/electron/**`, `*.cjs`, `index.html`, `package.json`, `README.md`).

Mantido apenas o delta de marca/tela. Deltas funcionais de A→C foram descartados (lista abaixo).
`scripts/brand-codemod.mjs` definiu o escopo de marca: só literais de string/template e texto JSX;
nunca identificadores, chaves de objeto, comentários, caminhos/pacotes/env, `Hermes.app`/`Hermes.com`.

## Arquivos alterados (6, +77/−14)

| Arquivo | Mudança |
|---|---|
| `apps/desktop/product-identity.cjs` | identidade padrão `bee.bot`/`beebot`/`br.com.beesy.beebot`; `light` e `bundled` mantêm a identidade Hermes upstream |
| `apps/desktop/electron/product-identity.test.ts` | expectativas do padrão `bee.bot` e guarda "só a variante padrão carrega a marca bee.bot; light e bundled mantêm Hermes" |
| `apps/desktop/electron/oauth-login-window.ts` | título da janela silenciosa → `Connecting to bee.bot Cloud agent…`; título não-silencioso continua em `shellMessages.oauthWindowTitle()` |
| `apps/desktop/electron/oauth-login-window.test.ts` | expectativa da janela silenciosa → `bee.bot` |
| `apps/desktop/electron-builder.config.cjs` | `maintainer`/`publisherDisplayName: Beesy`, `linuxSynopsis`, bloco `desktop.entry` (`Name`, `GenericName: bee.bot`, `StartupWMClass: appId`, `Comment`); AppImage e publish linux preservados |
| `apps/desktop/README.md` | seção "Product identity and variants" com a tabela de variantes |

## Decisões de escopo

- **Identidade por variante:** padrão/canary/independent = `bee.bot`; `light` e `bundled` continuam
  Hermes. Por isso `main.ts` (mensagem do remote token na variante light) ficou intocado.
- **Copy de auth fica em `shell-wording.ts`**, que não está no manifesto e ainda emite Hermes
  (clássico/redesign). Para não introduzir cópia duplicada nem quebrar `electron/shell-wording.test.ts`,
  `backend-health.ts`, `native-auth-decisions.ts`, `main.ts` e o título não-silencioso do OAuth
  continuam usando `shellMessages`. A marca dessas mensagens pertence ao lote de vocabulário/i18n.
  (O merge 3-vias inlinava `bee.bot` nesses arquivos, mas isso removia a preferência de shell e
  deixava a suíte vermelha em um teste fora do manifesto — recusado.)
- **`index.html` / `package.json`:** único delta era remoção de preload de fonte e versões de
  dependências (assunto funcional), não marca. Não portado.
- **APAGADO-UPSTREAM:** `electron/dashboard-token.ts`, `electron/dashboard-token.test.ts` e
  `scripts/brand-codemod.mjs` existem em C e foram removidos upstream na 1.1.2. Mantidos ausentes;
  o codemod era ferramenta de migração, não runtime.

## Deltas A→C não portados (fora do escopo de marca)

`api-transport.ts`, `appimage-payload.ts`, `channel-build-version.test.ts`, `connection-config.ts`,
`connection-registry.ts`, `desktop-remote-route.ts`, `gateway-file-download-transport(.test).ts`,
`hardening.ts`, `native-oauth-login.ts`, `remote-liveness.ts`, `source-backend.ts`,
`ssh-connection.ts`, `updater-process(.test).ts`, `updater/app-installer-strategy.test.ts`,
`updater/app-installer.ts`, `updater/mac(.test).ts`, `user-launcher-install.test.ts`,
`index.html`, `package.json`.

## Testes

- **Grupo do brief** (`src/i18n` + identidade):
  - `pnpm exec vitest run src/i18n` → 16 arquivos passed, 102 testes passed; 1 arquivo failed:
    `src/i18n/bot-vocabulary.test.ts` (`Cannot find module './bot-vocabulary'`) — já vermelho na base,
    `bot-vocabulary.ts` não está no manifesto (outro lote).
  - `node -e "require('./product-identity.cjs')"` →
    `{"displayName":"bee.bot","appId":"br.com.beesy.beebot","channel":"latest","appNamePascal":"Hermes"}`.
- **Electron (manifesto, sem os arquivos sabidamente quebrados pelo ambiente):**
  62 arquivos passed, 1 skipped; **1169 testes passed**, 13 skipped. Inclui `oauth-login-window`,
  `product-identity`, `native-auth-decisions`, `backend-health`, `cloud-*`, `ssh-gateway-attach` etc.
- **`electron/shell-wording.test.ts`** rodado à parte com os dois testes alterados: 3 arquivos,
  29 testes, tudo passed (sem regressão).
- **Vermelho de ambiente na base** (não causado por este lote, `base-electron.log`): `app-icon`,
  `window-below`, `updater/checkout-source` → `Electron failed to install correctly`;
  `desktop-uninstall` ×3 → cwd `/srv/...` vs `TMPDIR`; `git-review-ops`, `hardening` ×3,
  `local-gateway` → `EINVAL` de socket unix longo/permissões de root.
- **Typecheck/lint:** `pnpm run typecheck` só falha em `src/i18n/bot-vocabulary.test.ts`
  (pré-existente, fora do manifesto). `oxlint` aborta com exit 132 (SIGILL) neste ambiente.

## Prova de causalidade

Reverter a árvore inteira deixa a suíte verde na base porque os testes foram atualizados junto com o
código (as expectativas antigas continuam válidas para o código antigo) — logo o recipe literal não
isola. Prova usada: aplicar **apenas os dois arquivos de teste** sobre a base.

- Base + testes apenas (`proof-base-tests-only2.log`):
  `2 failed | 22 testes: 4 failed | 18 passed` —
  `oauth-login-window` (título silencioso bee.bot), `product-identity` (padrão bee.bot, guarda das
  variantes, MSIX da store).
- Patch completo (`proof-after.log`): `2 passed | 22 passed`.

## Interação conhecida

`electron/shell-wording.ts` (fora do manifesto) ainda produz copy Hermes; a marca ali fica para o
lote de vocabulário/i18n. Nenhum arquivo fora do manifesto foi editado.