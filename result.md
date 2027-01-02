# H112SLASH — resultado

Porte do menu `/` configurável da versão em uso (`C`) para `front/v1.1.2` (`HEAD 7bb5d201`), mantendo
os ganhos do upstream e trazendo **apenas** a feature de slash-menu.

- A = `refs/bee/extra/278c487ed1e9bfa2a0d653fc72b834826abd335f` (base upstream v0.23.5)
- C = `refs/bee/extra/c40316a5c6a45fa9afd20e39768b77d22f529a29` (v0.23.5+155.gc40316a5c)
- Branch de trabalho: `front/H112SLASH-dev-7bb5d200f9d`

A e C não têm merge-base; o diff A..C inclui todo o fork. O merge 3-vias foi ponto de partida e o
resultado foi curado: **só** entraram o campo `menu`, o filtro por disponibilidade do perfil, a config,
contratos, docs e testes.

## Resolução por arquivo

| Arquivo | Disposição |
|---|---|
| `apps/desktop/src/app/chat/composer/hooks/use-slash-completions.test.tsx` | Copiado de C (HEAD==A, C superset). |
| `apps/desktop/src/app/chat/composer/hooks/use-slash-completions.ts` | Bloco curado do menu após `filterDesktopCommandsCatalog(rawCatalog, sessionId)`; mantidos `sessionId`, `translateNow`, `$setupGuideOnboarding`. Imports `canonicalDesktopSlashCommand`/`desktopAvailableSlashCommands`, `t` nas deps. |
| `apps/desktop/src/lib/desktop-slash-commands.ts` | `menu?` em `CommandsCatalogLike` + `desktopAvailableSlashCommands`; preservado `rememberDesktopCommandsCatalog` da HEAD. |
| `apps/desktop/src/lib/desktop-slash-commands.test.ts` | Teste de preservação do menu, sem tocar pares/`skill_count`. |
| `apps/shared/src/gateway-contract.generated.ts` | Só `menu?: string[][]`. |
| `apps/shared/src/gateway-contract.openrpc.json` | Só a property `menu`. |
| `hermes_cli/config_defaults.py` | Só `desktop.slash_menu: []`. |
| `tests/tui_gateway/test_command_catalog_menu.py` | NOVO, copiado de C. |
| `tui_gateway/command_discovery.py` | `_SLASH_MENU_LIMIT`, `_catalog_menu(load_cfg)`, wire em `_build_command_catalog` e `_copy_catalog`. |
| `tui_gateway/contracts/tools_commands.py` | Só `menu: list[list[str]]`; mantidos `retired`/`plugin_busy_commands`. |
| `apps/desktop/e2e/core/slash-menu-config.spec.ts` | JA-NO-RAMO (HEAD==C, ausente em A); não tocado. |
| `apps/desktop/e2e/slash-menu-config.spec.ts` | Ausente em A, C e HEAD; **ignorado** (equivalente em `e2e/core/`). |

### Não trazido de C (deliberado)
Remoções/refactors alheios à feature: nomes aposentados, catálogos de sessão, backup, remoções de
i18n, `TUI_HIDDEN`/density/sessions, mudanças de details, etc. O upstream 1.1.2 foi preservado.

### Edição fora do manifesto (justificada)
`apps/docs/content/en/user-guide/desktop.md` recebeu a seção **Slash command menu** com exemplo YAML.
Não ressuscitei `website/docs/user-guide/desktop.md` (a HEAD moveu as docs para `apps/docs/`). Sem isso
o `tests/ci/test_docs_drift.py` reprovaria a nova chave `desktop.slash_menu` (baseline vazio).

## Testes do grupo

TS (`apps/desktop`):
```
pnpm exec vitest run src/app/chat/composer/hooks/use-slash-completions.test.tsx src/lib/desktop-slash-commands.test.ts
 Test Files  2 passed (2)
      Tests  38 passed (38)
```

Python:
```
uv run pytest -q tests/tui_gateway/test_command_catalog_menu.py
10 passed
```

Docs drift: `docs drift: ok (0 config keys, 0 slash commands still baselined)`.
`ruff check` nos arquivos Python: `All checks passed!`. `oxfmt --check` nos TS: OK.

## Prova de causalidade

Produção revertida para a base (`7bb5d201`), **mantendo os testes novos**:

TS — `4 failed | 34 passed`, ex.:
```
FAIL useSlashCompletions > shows exactly the configured rows for a bare slash
AssertionError: expected [ Array(4) ] to deeply equal [ '/premium' ]
 Test Files  1 failed | 1 passed (2)
      Tests  4 failed | 34 passed (38)
```

Python:
```
FAILED tests/tui_gateway/test_command_catalog_menu.py::test_six_entries_keep_file_order_and_descriptions
E   KeyError: 'menu'
...
10 failed in 3.43s
```

Produção restaurada do HEAD: TS `38 passed`, Python `10 passed` (saídas acima).

Nota: o teste `preserves the curated slash menu...` em `desktop-slash-commands.test.ts` passa também
na base porque o spread preserva `menu` em runtime; a prova real está nos testes de
`use-slash-completions.test.tsx`, que falham na base sem a feature.