# PAINELBEE3MARCA — Rebrand visível do bee.bot Desktop

## Objetivo
Remover as strings visíveis em inglês "Hermes"/"Nous" do bee.bot Desktop
(`apps/desktop/src`), aplicando o mapa de marca, sem tocar identificadores, comandos,
caminhos, variáveis, locales não-ingleses nem plugins de locale dividido.

Mapa aplicado: `Hermes Desktop`→`bee.bot Desktop`; `Hermes Agent`→`bee.bot`;
`Hermes Cloud`→`bee.bot Cloud`; `Nous account/subscription/credits`→`bee.bot …`;
`Nous`→`bee.bot`; `Hermes`→`bee.bot`.

## Escopo e técnica
- Substituições **literais, com guarda de contagem** (cada string precisava casar o número
  esperado de ocorrências), somente em valores de string — nunca em chaves/identificadores.
- Não alterados: identificadores (`updateHermes`, `titleNous`, …), `hermes` minúsculo
  (binário/comando), `~/.hermes`, `HERMES_HOME`, caminhos, envs, nomes de API.
- Barreira respeitada: `hermes_cli/`, Python, shell, locks, `.github/`, e locales
  `es_`,`de_`,`fr_`,`ja_`,`ru_`,`zh_`,`ar_` permanecem intactos.

## Arquivos alterados
- 31 catálogos `apps/desktop/src/i18n/en*.ts` (135 ocorrências de marca em valores).
- `store/browser-tab-title.ts` (`APP_NAME='bee.bot'`) + teste; `store/profile.ts`
  (`DEFAULT_AGENT_DISPLAY_NAME='bee.bot'`) + teste.
- Stores: `gateway.ts`, `onboarding.ts`, `onboarding-scope.ts`, `projects.ts`,
  `profile-share.ts`, `prompts.ts`, `send-diagnostics.ts`, `session-no-reply.ts`,
  `wake-word.ts` (+ testes de `projects`, `projects-move`, `wake-word`).
- Libs: `lib/boot-failure.ts` (+ teste), `lib/browser-notifications.ts`, `lib/yolo-session.ts`.
- Gateway/UI: `app/gateway/hooks/use-gateway-boot.ts`, `use-gateway-request.ts`,
  `components/assistant-ui/thread/status.tsx`, `main.tsx`, `sdk/index.ts`,
  `api/dial-readiness.ts`.
- Teste ajustado pela mudança de copy: `store/onboarding-local-runtime.test.ts`.

## Provas
### Prova 1 — marca em i18n en* (`grep -o "Hermes\|Nous" apps/desktop/src/i18n/en*.ts | wc -l`)
Resultado: **20**, todas **chaves de identificador** (valores já com `bee.bot`):
`en.ts`: `sshHermesPathTitle`, `sshHermesPathDesc`, `sshHermesPathPlaceholder`,
`updateHermes` (x2), `messageHermes`, `talkToHermes`, `restartHermesFailed`,
`restartHermes`, `errorOpenHermesFolder`, `errorOpenHermesFolderFailed`, `reviewedByNous`;
`en_billing.ts:titleNous`; `en_boot.ts:startingHermesDesktop/startingHermes/restartHermes`;
`en_catalog_install.ts:requiresHermes`; `en_desktop_commands.ts:historyHermes`;
`en_gateway_host.ts:needsNous`; `en_uninstall_section.ts:uninstallHermes`.

### Prova 2 — marca em todo `apps/desktop/src`
**Não zerada neste escopo.** Justificativas (barreira + limite de 60 arquivos):
- Locales não-ingleses (`i18n/es.ts` 280, `fr.ts`, `de.ts`, `zh.ts`, …) — barreira explícita.
- Plugins de locale dividido: `plugins/hermes-bots/redesign-wording.ts` (179),
  `canonical-group-locales.ts` (126), `cross-gateway-locales.ts` (38), `i18n.ts` (60).
- Arquivos de copy fora do escopo do brief: `app/settings/cloud-machines-copy.ts` (331),
  `app/discovery/first-time-copy.ts` (157), `i18n/redesign/en.ts` (86),
  `app/settings/settings-pages-copy.ts` (72), `settings-home-copy.ts` (63),
  `app/discovery/usage-stats-copy.ts` (36), `discovery-copy.ts` (36),
  `i18n/portal-composer-copy.ts` (24), `lib/mcp-dashboard-oauth.ts`.
- Mantidos de propósito (não são marca visual de produto): `hermes` minúsculo (binário),
  mensagens internas de timeout do gateway e comentários.
Rebrandar todo esse residual estouraria o teto rígido de 60 arquivos e quebraria dezenas
de testes que ainda afirmam o texto antigo.

### Prova 3 — typecheck
`pnpm --dir apps/desktop typecheck` → **exit 0** (após instalar as dependências do
workspace; via `tsrs`).

### Prova 4 — lint
`pnpm --dir apps/desktop lint` → `oxlint: 0 error(s), 0 new warning(s) in diff`.

### Prova 5 — testes
- Requisito do brief: `src/store/browser-tab-title.test.ts` → **4/4 passam**.
- Testes tocados: `profile`, `projects`, `projects-move`, `wake-word`,
  `onboarding-local-runtime` → **verdes**; `boot-failure` (marca: heading/console) verde.
- **Falhas pré-existentes** (não causadas por esta mudança): `lib/boot-copy.test.ts` (5) e
  `components/boot-failure-overlay.test.tsx` esperam "Hermes", mas `en_boot` já vinha
  `bee.bot` do PAINELBEE2; `boot-failure.test.ts` (2) e `onboarding-run.test.ts` (1) falham
  porque o PAINELBEE2 fixou `PORTAL_SHELL_RELEASE_ENABLED=false` (remove "Start in classic").
- Suíte completa (`pnpm test`) **não conclui em 1500s** neste host e apresenta centenas de
  falhas ambientais/pré-existentes (node 22 < 26, defaults de portal do PAINELBEE2), sem
  relação com o rebrand — não serve como gate de regressão aqui.

### Prova 6 — build webapp
`pnpm --dir apps/desktop build:webapp` → **exit 0**;
`grep -c ">bee\.bot<" apps/desktop/dist-webapp/index.html` → **1** (`<title>bee.bot</title>`).

### Prova 7 — teto de arquivos
`git diff --name-only | wc -l` = **58** + este relatório = **59 arquivos** (≤ 60).

## Ambiente
- Node 22.23.5 (engines pedem `>=26`; apenas *warnings* com `engine-strict` desligado).
- PNPM bare 12.30.1, mas o repo fixa 12.15.0 (`pm/lock.json`); build/instalação interna
  usaram `pnpm@12.15.0` (prefixo temporário) e `pnpm_config_engine_strict=false`.
  Nenhum arquivo de lock/`package.json` foi alterado.

## Pendências / riscos
- Residual visível de marca nos arquivos de copy e plugins listados na Prova 2 (fora do
  escopo por teto de 60 arquivos / barreira non-en). Recomenda-se uma onda dedicada,
  com orçamento de arquivos e atualização dos testes correspondentes.
