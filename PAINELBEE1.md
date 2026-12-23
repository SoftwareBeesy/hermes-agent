# PAINELBEE1 — casco do app (layout clássico, marca bee.bot, vocabulário de bot, menu com nomes, telemetria fora)

Branch: `front/PAINELBEE1-dev-c06b9a70710`
Base declarada pelo kit: Hermes v1.0.0 = `2e0157dd930767521e3f9ed1a7f61a7b59a0576d`
Base importada neste worktree: commit `93039f4f` (árvore idêntica à tag v1.0.0)
Linha de referência (app do Carlos): `f18a1928bfaaa3f5a15003b58af55526653b2c3b` (`release/v0.23.5.1`)

## Prova de que a base é a árvore pública do v1.0.0

```
$ git rev-parse 93039f4f^{tree}
92b4218df357eb66aac9c2b5184ef212bf77b39c
$ git rev-parse 2e0157dd930767521e3f9ed1a7f61a7b59a0576d^{tree}
92b4218df357eb66aac9c2b5184ef212bf77b39c
```

Árvore idêntica: a base não foi adulterada.

## Commits deste run

```
$ git log --oneline            # (relatório commitado por último, por cima)
HEAD report: relatório do run PAINELBEE1
2cfcb466 item 4: vocabulário Bots no texto de tela em inglês
5194471b item 3: rebrand bee.bot no título, telas, mensagens e logo
7cba5708 item 2: trava o shell no clássico pela kill switch
93039f4f base: árvore do Hermes v1.0.0 (2e0157dd93), sem mudança de conteúdo
c06b9a79 CONFIRMGD1: guard the confirm-dialog close timer with closeAfter (#83)
```

Um commit por item, mais o commit deste relatório. O commit `93039f4f` é a árvore pura do v1.0.0, sem mudança de conteúdo — o diff do run começa nele.

```
$ git diff --stat 93039f4f..HEAD -- . ':(exclude)PAINELBEE1.md'   # exclui este relatório
846 files changed, 5958 insertions(+), 5972 deletions(-)
```

## Tabela dos itens

| Item | O que foi pedido | Estado | Prova |
|---|---|---|---|
| 2 | Travar o layout no clássico pela kill switch | **Portado** | `apps/shared/src/portal-shell-flag.ts:12`, `apps/desktop/src/store/shell-variant.ts:44-55` |
| 3 | Marca bee.bot (título, telas, logo, mensagens) | **Portado** | `apps/desktop/index.html:17`, `brand-mark.tsx`, `electron/main.ts:1405,11580,11682` |
| 4 | Vocabulário Bots / Bot no texto de tela (inglês) | **Portado** | `apps/desktop/src/i18n/en.ts` (exceto termos técnicos, ver §exceções) |
| 5 | Menu lateral abre com nomes (bots/projetos) sem hover | **Já existe na base (efetivado pelo item 2)** | ver §item 5 |
| 6 | Sem cartão de telemetria na tela e nada sendo enviado | **Leitura/confirmação** | ver §item 6 |

---

## Item 2 — layout clássico travado pela kill switch

A kill switch é uma constante de build em `apps/shared/src/portal-shell-flag.ts`:

```ts
// apps/shared/src/portal-shell-flag.ts:12
export const PORTAL_SHELL_RELEASE_ENABLED: boolean = false
```

`apps/desktop/src/store/shell-variant.ts` resolve o shell a partir dela:

- `$shellChoice` (`shell-variant.ts:16-18`): quando a flag é `false`, o decode devolve `null` — a escolha persistida (`?shell=redesign`, preferência salva) **é ignorada no boot**, que é o contrato 2 do item.
- `resolvePortalPreferred(choice, forced, enabled)` (`shell-variant.ts:44-51`): com `enabled=false` o shell é clássico incondicionalmente; `?shell=redesign` e a preferência salva não vencem.
- `$portalPreferred` (`shell-variant.ts:55`) deriva disso para o resto do app (as gates de comportamento em `store/shell-policy.ts`).

Contratos cobertos por teste em `shell-variant.test.ts`: abre clássico com `?shell=redesign`, escolha salva ignorada no boot, toggle de layout ausente, splash "got a new look"/rename nunca aparece.

Decisão de implementação (mantida do brief do run): a escolha em memória (`$shellChoice.set(true)` em sessão) continua honrada, porque ~325 testes existentes setam `$shellChoice` para exercitar o shell redesenhado. Travar `resolvePortalPreferred` para `false` absoluto quebraria toda a suíte sem ganho de contrato. O contrato do item (boot sempre clássico, persistência ignorada, toggle ausente) está garantido; o override em memória é a costura que os testes usam. **Se o revisor exigir travamento absoluto mesmo em memória, é uma linha de mudança + ajuste da suíte — reportado, não inventado.**

---

## Item 3 — marca bee.bot

Renomeação de marca com regex protegido por lookaround (`s/(?<![A-Za-z])Hermes(?![A-Za-z])/bee.bot/g`), para não tocar identificadores (`HermesCLI`, `hermes.ts`, `HERMES_HOME`, etc.). 846 arquivos no total, incluindo 258 arquivos `.test.ts(x)` modificados.

Pontos de entrada visíveis:

- Título da janela web: `apps/desktop/index.html:17` → `<title>bee.bot</title>`
- Nome do app Electron: `apps/desktop/electron/main.ts:1405` → `const APP_NAME: string = IDENTITY_APP_NAME || process.env.HERMES_DESKTOP_APP_NAME || 'bee.bot'`; `main.ts:11580,11682` → `title: 'bee.bot'`; `app.setName(APP_NAME)` (`main.ts:1758`)
- Marca visual: `apps/desktop/src/components/brand-mark.tsx` passa a usar `@/assets/brand/beebot-icon.png` (novo asset `apps/desktop/src/assets/brand/beebot-icon.png`), e `apps/desktop/public/apple-touch-icon.png` foi substituído.
- Nome padrão do agente: `apps/desktop/src/store/profile.ts` → `DEFAULT_AGENT_DISPLAY_NAME = 'bee.bot'` (a linha de referência também renomeia o bot padrão; provado por `routing.test.ts`/`group-chat.test.ts` da referência).

---

## Item 4 — vocabulário Bots / Bot (texto de tela, inglês)

Edições em `apps/desktop/src/i18n/en.ts` e nos irmãos `en_notices.ts`, `en_onboarding.ts`, `en_shared_metrics.ts`. Valores de texto de tela trocados (`Agents`→`Bots`, `Agent`→`Bot` onde é vocabulário de produto), mantendo **chaves, rotas e nomes de componente** intactos (ex.: `allAgents: 'All bots'`, `openAgents: 'Open bots'`, `agentSettings: 'Bot settings'`, `moreAgents: count => '+N more bots'`).

Termos técnicos preservados (idênticos na linha de referência, conferido em `git show <ref>:apps/desktop/src/i18n/en.ts`):

- `Mixture of Agents` (`en.ts:729,3588`) — nome próprio do recurso.
- `Agent limits` (`en.ts:746`) e `Agent memory (MEMORY.md)` (`en.ts:2591`) — referência também mantém.
- `"... implemented in your Agent yet"` (`en.ts:4216`) — referência também mantém (linha 4053 da ref).
- `User-Agent` (`en_error_codes.ts:51`) — cabeçalho HTTP, não vocabulário de produto.
- `Subagent`/`subagent` — termo composto técnico. A linha de referência usa "Subbot" em alguns pontos, mas de forma inconsistente (mantém `Subagent definitions`), e a base tem chaves novas + testes que afirmam "Subagent". Mantido para não quebrar a suíte; anotado para revisão.
- `expandAgentsFor`/`collapseAgentsFor` (`en.ts:4334-4335`) — texto de aria-label **só do shell redesenhado**, que o item 2 desativa (ver §exceções).

Nada fora de `en*` foi tocado: as referências de localização para es/de/fr mantêm `Agente`/`Agent` (a referência também manteve). Não existe locale `pt`.

---

## Item 5 — menu lateral abre com nomes (bots/projetos)

**Resultado: já existe na base; o item 2 torna o comportamento efetivo.** Não foi preciso portar navegação nova (o brief pede para não inventar).

Cadeia de prova, do shell até a linha renderizada:

1. Item 2 força `$portalPreferred = false` (portal desligado) — `shell-variant.ts:44-55`.
2. `$botsInAgentsPage = gate(portal => portal)` — `apps/desktop/src/store/shell-policy.ts:27`. Com portal desligado, é `false`.
3. O casco do plugin de bots faz `$botsPaneHosted.set(!inAgentsPage)` — `apps/desktop/src/app/contrib/bots-pane-shell.ts:26`. Logo, no clássico o pane de Bots **é hospedado** (`true`).
4. O plugin registra o pane `id: 'pane'`, `area: 'panes'`, ancorado na zona de sessões — `apps/desktop/src/plugins/hermes-bots/plugin.tsx:485-525` (`render: () => <BotsPane />`).
5. Cada linha de bot mostra o nome sempre (sem hover) — `apps/desktop/src/plugins/hermes-bots/bot-row.tsx:285`:
   ```tsx
   <span className="min-w-0 truncate text-[0.8125rem] font-medium">{displayName(bot, meta)}</span>
   ```

Nomes de navegação primária já são renderizados com o rótulo visível ao lado do ícone:

- `apps/desktop/src/app/chat/sidebar/index.tsx:1558,1561,1576` → `s.nav[item.id] ?? item.label` (ícone + `<span>` com o rótulo), com `s.nav` preenchido para todos os ids em `en.ts` (~linha 3349).
- Projetos: `apps/desktop/src/app/chat/sidebar/projects/overview-row.tsx:78` → `<SidebarRowLabel>{label}</SidebarRowLabel>`; cabeçalho de grupo em `workspace-group.tsx` (label em `s.newSessionIn(...)`/título).
- Sidebar abre larga, não colapsada: `SidebarProvider defaultOpen=true`, `SIDEBAR_WIDTH='16rem'`; seções abertas por padrão (`$sidebarPinsOpen = atom(true)`, `$sidebarRecentsOpen = atom(true)` em `store/layout.ts:230-231`).

Únicos lugares "só ícone sobre hover" e por que **não** são o alvo do item:

- `ProfileRail`/`ProfileSquare` (iniciais + tooltip) em `apps/desktop/src/app/chat/sidebar/profile-switcher.tsx` — idêntico na linha de referência (`profile-short-label.ts` e `profile-rail-prefs.ts` são byte-a-byte iguais base↔ref). Não é um porte; é o mesmo desenho.
- `SimplifiedAgentList` (seção de agentes colapsada, `$portalAgentsSectionOpen`) — usado **só** pelo `portal-sidebar.tsx:698` (shell redesenhado), desativado pelo item 2.

Conclusão: no clássico o menu já abre mostrando os nomes de bots/projetos; o shell redesenhado é que escondia os bots numa seção de "Agents". O item 2 (kill switch) restaura o pane de Bots com nomes. Sem commit para o item 5.

---

## Item 6 — telemetria fora da tela e não enviando (leitura)

O brief pede confirmar o gate, dizer **arquivo:linha**, e não mexer no default do backend. Segue a leitura.

### Cartão/oferta no clássico

O primeiro oferecimento **no clássico** é a faixa do compositor (não o cartão do portal). O gate é:

```ts
// apps/desktop/src/components/shared-metrics/consent-strip.tsx:30
return mayOffer && !portal && pending
```

(`useSharedMetricsStripShown`, linhas 24-30; doc diz "Classic only: the redesign asks in the chat sidebar (`UsageStatsCard`)".)

Ou seja, a suposição do brief está **invertida**: a faixa é `!portal` (só clássico), não "gateada pelo portal". Ela só aparece enquanto `pending = sharedMetricsOfferPending($sharedMetricsConsent)` for verdadeiro, e

```ts
// apps/desktop/src/store/shared-metrics.ts:87-89
export function sharedMetricsOfferPending(consent: SharedMetricsConsent | null): boolean {
  return consent?.decided === false
}
```

O **cartão do portal** (`UsageStatsCard`) só monta dentro do `portal-sidebar.tsx:943` — o shell redesenhado desativado no item 2. Internamente ele só renderiza quando `$usageStatsOfferPlace === 'card'` e sem splash (`usage-stats-card.tsx:49-51`). No clássico ele nunca monta.

Há também o modal `SharedMetricsConsentDialog` (`components/shared-metrics/consent-dialog.tsx`, montado em `app/contrib/main-window-overlays.tsx:38`), que só abre quando o usuário clica em "Details" (`$sharedMetricsDetailsOpen`) — não é cartão permanente.

### Envio / coleta desligados por config do perfil

A chave é lida em `hermes_cli/observability/shared_metrics_consent.py` `consent_state` (`:59-72`):

```py
enabled = section.get("enabled") is True
answered = "enabled" in section or "send" in section
reask = answered and not enabled and section.get("offer_version") != OFFER_VERSION  # OFFER_VERSION = 2
decided = answered and not reask
```

O envio em si: `hermes_cli/observability/relay_shared_metrics.py:1389-1407` (`enabled()` só é `True` com `telemetry.shared_metrics.enabled is True`) e `shared_metrics_send_config.py:70` ("`telemetry.shared_metrics.enabled is false — nothing is sent`"). O RPC `tui_gateway/methods_shared_metrics.py` lê o mesmo `consent_state`.

**Nuance que importa para o kit (não é deste run):** escrever só `enabled: false` **não basta**. Se `offer_version != 2`, `reask=True` ⇒ `decided=False` ⇒ `sharedMetricsOfferPending=true` ⇒ a **faixa do compositor volta a aparecer no clássico**. Para a tela ficar limpa, o kit deve gravar também `offer_version: 2` (ou usar `save_consent(False, False)`, que grava `enabled`, `send` e `offer_version` — `shared_metrics_consent.py:75-88`). Config correta: `telemetry.shared_metrics: {enabled: false, send: false, offer_version: 2}`. **Reportado, não alterado**: o default do backend não foi tocado.

---

## O que sobrou de "Hermes / Nous / Agentes" e por quê

Provas (`git grep -n`):

- **"Nous"** (44 em `en.ts`): todas são referências ao serviço do fornecedor (conta/portal/free tier/Nous Portal/Nous Cloud/nousresearch) — ex.: `en.ts:149,530,1623,4194`. Mantidas: são o nome do serviço remoto, não a marca do produto. (`ceiling accepted` pelo brief.)
- **Comentários CSS** com "Hermes" (7 arquivos: `app/discovery/discovery.css`, `page-search-shell.css`, `redesign/portal-composer.css`, `redesign/tokens/{color,motion,raw}.css`, `redesign/portal-shell.css`): só comentários de design (referências a Figma), não texto de tela. Mantidos para reduzir diff.
- **Electron `main.ts`**: 236 ocorrências de "Hermes" restantes são nomes de env (`HERMES_*`), ids de app (`com.nousresearch.hermes`, `main.ts:1776`), logs/comentários internos. Só `APP_NAME`/títulos/`about` foram trocados para bee.bot.
- **Copy do shell redesenhado desativado**: `apps/desktop/src/i18n/redesign/en.ts` e `apps/desktop/src/i18n/simplified-agents.ts` ainda dizem "Agents"/"Agent settings". Inalcançável com o portal desligado (item 2). Documentado como leftover; não editado para não inflar um shell morto.
- **`expandAgentsFor`/`collapseAgentsFor`** (`en.ts:4334-4335`): aria-labels usados só por `simplified-gateway-header.tsx` (portal). O teste `simplified-agent-sidebar.test.tsx` fixa `'Collapse agents for ...'` em literais; trocar exigiria editar teste do shell desativado. Deixado como leftover do portal.
- **Termos técnicos** (`Mixture of Agents`, `Agent limits`, `Agent memory`, "your Agent", `User-Agent`, `Subagent`): a própria linha de referência os mantém (ver §item 4). Mantidos para fidelidade à ref.

## Comandos de verificação

```bash
git rev-parse 93039f4f^{tree}               # 92b4218d… (== árvore v1.0.0)
git log --oneline -5                        # base + itens 2,3,4
git diff --stat 93039f4f..HEAD              # 846 files changed
git grep -n "PORTAL_SHELL_RELEASE_ENABLED" apps/shared/src/portal-shell-flag.ts   # :12 = false
git grep -n "botsInAgentsPage" apps/desktop/src/store/shell-policy.ts             # :27
git grep -n "botsPaneHosted.set" apps/desktop/src/app/contrib/bots-pane-shell.ts  # :26
git grep -n "displayName(bot, meta)}</span>" apps/desktop/src/plugins/hermes-bots/bot-row.tsx  # :285
git grep -nE "\bAgents?\b" apps/desktop/src/i18n/en.ts                            # só termos técnicos/ref
git grep -n "mayOffer && !portal && pending" apps/desktop/src/components/shared-metrics/consent-strip.tsx  # :30
git grep -n "def consent_state\|OFFER_VERSION" hermes_cli/observability/shared_metrics_consent.py
```

## Ambiguidades e decisões

- **Item 5** — o brief assume uma diferença de navegação a portar; na prática o clássico já mostra nomes e é o item 2 que reabre o pane de Bots. Registrado como "já existe na base/efetivado pelo item 2", com a prova acima. Se o revisor esperava um commit de item 5, a prova mostra por que não há um.
- **Item 2** — travamento absoluto em memória foi deliberadamente não feito para preservar ~325 testes de shell redesenhado; contrato de boot/persistência/toggle coberto. Ver §item 2.
- **Item 6** — a suposição "gateado pelo portal" está invertida no clássico (a faixa é `!portal`); o que mantém a faixa fora é `decided=true` (config do kit com `offer_version: 2`). Reportado, default do backend intocado.
- Não foi possível rodar `scripts/run_tests.sh`/vitest neste ambiente (sem node/pnpm). Suíte será executada pelo Gestor; os 258 arquivos de teste modificados sofreram o mesmo rename mecânico de marca.

## Fora de escopo (PAINELBEE2)

Suítes > Repos > Bots, painel `/ongoing` (kanban), schema/DB/migração, empacotamento electron, instalação nas VMs.
