# SOBRAS2 — recibo

Fecha as sobras "Nous Research" fora da vitrine (painel Sobre e blurbs de plugins/tiers) na linha
`release/v0.23.5.1`, sem tocar na `main`, e adiciona um guard de marca que trava o regresso.

## Base / referência

- BASE: `7de2f88f080df0862d4c347478b7de17f7e79d0e` (`release/v0.23.5.1`)
- Branch: `front/SOBRAS2-dev-7de2f889add`
- HEAD das provas: `7de2f88f080df0862d4c347478b7de17f7e79d0e` (working tree com as edições do card)

## Diagnóstico (medido)

Greps no bundle publicado (PR #84 já com a vitrine limpa) sobraram três pontos:

- `electron-main.mjs` — 2× `copyright: "Copyright © 2026 Nous Research"` (painel Sobre/Ajuda). Fonte:
  `apps/desktop/electron/main.ts:1803` e `:16712` (segundo dentro de `showAboutPanelFresh()`).
- `assets/actions-*.js` — `Built and maintained by Nous Research.` Fonte:
  `apps/desktop/src/i18n/en_catalog.ts:71` (`catalog.tiers.official.blurb`).
- Irmão na mesma vizinhança: `en_catalog.ts:72` (`catalog.tiers.verified.blurb`) ainda dizia
  `verified by Nous.` — mesmo bloco `tiers`, fechado no mesmo par.

Antes do conserto: `grep -n "Nous Research" apps/desktop/src/i18n/en_catalog.ts` → 1 linha;
`grep -n "copyright:" apps/desktop/electron/main.ts` → duas linhas com `Nous Research`.

## Conserto

### Catálogo (blurbs de plugins/tiers)

- `apps/desktop/src/i18n/en_catalog.ts`
  - `:71` `official.blurb` → `Built and maintained by Beesy.`
  - `:72` `verified.blurb` → `From the company behind the integration, verified by Beesy.`

### Painel Sobre (Electron)

- `apps/desktop/electron/main.ts`
  - `:1803` e `:16712` `copyright:` → `Copyright © 2026 Beesy`.
  - Nada mais no arquivo: o comentário de `:6755` (provider OAuth "Nous Research"), `APP_NAME`,
    `appId` e `product-identity.cjs` ficaram intocados.

### Modal de instalação de plugin (`reviewedByNous`)

O modal mostra `reviewedByNous` quando o plugin é "verified"
(`src/app/settings/plugin-install-modal.tsx:494`). Trocado só o nome próprio `Nous` → `Beesy` na
linha de cada locale (`grep -n reviewedByNous` confirmou cada linha antes da edição):

| Arquivo | Linha | Antes | Depois |
|---|---|---|---|
| `src/i18n/en.ts` | 806 | `Reviewed by Nous.` | `Reviewed by Beesy.` |
| `src/i18n/de.ts` | 857 | `Von Nous geprüft.` | `Von Beesy geprüft.` |
| `src/i18n/es.ts` | 860 | `Revisado por Nous.` | `Revisado por Beesy.` |
| `src/i18n/fr.ts` | 859 | `Examiné par Nous.` | `Examiné par Beesy.` |
| `src/i18n/ar_settings.ts` | 223 | `راجعته Nous.` | `راجعته Beesy.` |
| `src/i18n/ja_plugins.ts` | 33 | `Nous がレビュー済み。` | `Beesy がレビュー済み。` |
| `src/i18n/ru_plugins.ts` | 69 | `Проверен Nous.` | `Проверен Beesy.` |
| `src/i18n/zh.ts` | 689 | `已由 Nous 审核。` | `已由 Beesy 审核。` |
| `src/i18n/zh-hant_settings.ts` | 86 | `已由 Nous 審核。` | `已由 Beesy 審核。` |

### Teste de UI afetado

- `apps/desktop/src/app/settings/plugin-install-modal.test.tsx:116` e `:195` — expectativas
  `'Reviewed by Nous. Installs for …'` → `'Reviewed by Beesy. Installs for …'`.

## Decisão do cabeçalho (sem linha `// Beesy`)

O cabeçalho da barra lateral **não** ganha `// Beesy`; nenhuma string nova foi criada. Medido na
release:

- `src/app/chat/sidebar/portal/` não existe nesta branch (`portal-sidebar-head.tsx` com
  `WORDMARK_CAPTION = '// Nous Research'` só existe na `main`).
- Não há uso de `BrandMark`/wordmark em `src/app/chat/sidebar/` nesta release.
- O recibo anterior `docs/beesy/recibos/PORTBUI1.md` já registrou: "`// Nous Research` … não existe
  nesta release; documentado, não inventado".
- `grep -rn "// Nous Research\|WORDMARK_CAPTION" src/app/chat/sidebar` → 0 linhas.

Portanto `grep "// Beesy"` = 0 é decisão, não pendência. O print da barra lateral aberta (pacote
novo) será anexado ao card pelo coordenador após o build. Não havia `// Nous Research` no código da
release, então a decisão não mudou.

## Guard (o que trava + prova de mutação)

Arquivo novo: `apps/desktop/src/i18n/brand-nous-research.test.ts` (vitest, projeto `ui`).

1. **Catálogos**: importa `TRANSLATIONS` de `./catalog`, percorre todos os locales e todas as folhas
   string (helper `leaves()` como em `catalog-completeness.test.ts`) e falha se alguma casar
   `/Nous Research/i`, com a mensagem `locale.caminho → valor`. Asserções positivas:
   `TRANSLATIONS.en.catalog.tiers.official.blurb`, `...tiers.verified.blurb` e
   `settings.plugins.installModal.reviewedByNous` contêm `Beesy` (o caminho real de
   `reviewedByNous` é `settings.plugins.installModal.reviewedByNous`).
2. **Electron (Sobre)**: lê `apps/desktop/electron/main.ts` como texto com
   `readFileSync(new URL('../../electron/main.ts', import.meta.url), 'utf8')`, extrai todo literal
   `copyright: '…'` por regex; exige ≥ 1, falha se algum casar `/Nous/i` e falha se algum não casar
   `/^Copyright © \d{4} Beesy$/`. Não faz grep no repo inteiro nem lê `dist/`.

### Prova por mutação

(a) `en_catalog.ts:71` revertido para `Built and maintained by Nous Research.`:

```
FAIL |ui| ... > en catalogs carry no "Nous Research" leaf
AssertionError: expected 'en.catalog.tiers.official.blurb → Bui…' not to match /Nous Research/i
"en.catalog.tiers.official.blurb → Built and maintained by Nous Research."
Tests  10 failed | 1 passed (11)        EXIT=1
```

Restaurado para `Built and maintained by Beesy.`.

(b) `main.ts:1803` revertido para `Copyright © 2026 Nous Research`:

```
FAIL |ui| ... > keeps every About-panel copyright literal on Beesy
AssertionError: expected 'Copyright © 2026 Nous Research' not to match /Nous/i
Tests  1 failed | 10 passed (11)        EXIT=1
```

Restaurado para `Copyright © 2026 Beesy`.

Saída final de PASS depois de restaurar:

```
Test Files  1 passed (1)
     Tests  11 passed (11)              EXIT=0
```

## Provas (comando + saída + exit code, HEAD `7de2f88f08`)

1. Guard:
   `pnpm exec vitest run --project ui src/i18n/brand-nous-research.test.ts`
   → `Tests 11 passed (11)`, EXIT=0.
2. Mutação (a) catálogo → EXIT=1 apontando `en.catalog.tiers.official.blurb`; mutação (b)
   copyright → EXIT=1 apontando `Copyright © 2026 Nous Research`; código restaurado; guard final
   EXIT=0 (acima).
3. `grep -n "Nous Research" apps/desktop/src/i18n/en_catalog.ts` → 0 linhas (exit 1).
   `grep -n "copyright:" apps/desktop/electron/main.ts` →
   `1803:  copyright: 'Copyright © 2026 Beesy'` e
   `16712:      copyright: 'Copyright © 2026 Beesy'`.
4. `pnpm exec vitest run --project ui src/app/settings/plugin-install-modal.test.tsx`
   → `Tests 22 passed (22)`, EXIT=0.
5. `pnpm run typecheck` → EXIT=0 (0 erros TS).
   `pnpm run lint` → EXIT=0, `395 problems (0 errors, 395 warnings)`; sem achado novo nos arquivos
   tocados.

Não rodei a suíte `test:ui` inteira nem `pnpm run build` (o coordenador constrói e mede o bundle).

## Resíduo conhecido (de propósito)

- Strings de conta/serviço "Nous" (Nous Portal, Nous account, Nous free tier, Nous Cloud, Nous
  service…) e o comentário OAuth de `main.ts:6755` ficam: não são vitrine/marca de app.
- Metadados de pacote/instalador intocados: `product-identity.cjs`, `electron-builder.config.cjs`,
  `package.json` (`author`), `scripts/set-exe-identity.mjs`,
  `apps/bootstrap-installer/src-tauri/tauri.conf.json`, `README.md`, `LICENSE`, `appId
  com.nousresearch.*`, `cliName hermes*`.
- `scripts/brand-codemod.mjs` não foi executado.
- `// Beesy` ausente por decisão (ver "Decisão do cabeçalho"), não por pendência.
