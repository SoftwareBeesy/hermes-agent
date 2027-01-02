# P112ACEITE2 — porte da série de aceite kanban

Origem: `release/v0.23.5.1` (ref `refs/bee/extra/c40316a5…`). Destino: `front/P112ACEITE2`
(base `front/v1.1.2`, HEAD inicial `e39724aad2`). Cada commit foi portado com adaptação à
estrutura local e prova vermelho-antes/verde-depois.

| Nº | SHA origem | Destino | Commit local | Arquivos tocados |
|---|---|---|---|---|
| 1 | `7bea868f00` | portar | `f4654adf3d` | `hermes_cli/kanban_pr_acceptance.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py` |
| 2 | `720c00e01b` | portar | `a99b113030` | `tools/kanban_tools_schemas.py`, `tests/tools/test_kanban_complete_metadata_schema.py` |
| 3 | `fe7ed733ff` | portar | `15b69e000a` | `hermes_cli/kanban_pr_acceptance.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py` |
| 4 | `66e2f61e22` | portar (test-only) | `d145a1e075` | `tests/hermes_cli/test_kanban_pr_acceptance.py` |
| 5 | `5ad8bdc325` | adaptar | `28006e1b92` | `hermes_cli/kanban_pr_acceptance.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py` |
| 6 | `f8d429385f` | adaptar | `39184b4672` | `hermes_cli/kanban_pr_acceptance.py`, `hermes_platform/resolver/known_dirs.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py`, `tests/tools/test_kanban_complete_acceptance_path.py` |
| 7 | `4b30db4af3` | adaptar | `759cdf5ee5` | `hermes_cli/kanban_pr_acceptance.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py` |
| 8 | `2423f901b5` | adaptar | `a52eaf5eab` | `hermes_cli/kanban_pr_acceptance.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py` |
| 9 | `5863e7ba51` | portar (test-only) | `02dde8a4f7` | `tests/hermes_cli/test_kanban_pr_acceptance.py` |
| 10 | `30fa5a30af` | adaptar | `dd36ca157a` | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py`, `tests/tools/test_kanban_complete_metadata_schema.py` |
| 11 | `5b5fc51fe2` | portar | `a21e5e7683` | `hermes_cli/kanban_pr_acceptance.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py` |

## Prova por commit

- 1: 4 falhas / 4 passes na base → 8 passes.
- 2: 3 falhas / 2 passes na base → 5 passes.
- 3: 2 falhas / 3 passes na base → 5 passes.
- 4: rota born-later vermelha coberta (mutante upstream; teste passa no destino).
- 5: 6 passes (`skipped/neutral`) + 1 reescrito.
- 6: 5 erros `AttributeError: _gh_candidate_dirs` na base → 10 passes no arquivo novo; 30 passes no principal.
- 7: 2 falhas na base → 7 passes.
- 8: 5 falhas na base → 6 passes.
- 9: 2 passes (teste de invariante; comportamento já entregue no commit 7).
- 10: 11 falhas na base → 21 passes (16 waiver + 5 schema).
- 11: 5 falhas na base → 5 passes.

## Validação final

- `tests/hermes_cli/test_kanban_pr_acceptance.py`: 65 passed.
- `tests/tools/test_kanban_complete_acceptance_path.py` + `tests/tools/test_kanban_complete_metadata_schema.py` +
  `tests/test_managed_runtime_resolution.py`: 20 passed.

## Notas

- Diffs da release não aplicam verbatim: o `kanban_pr_acceptance.py` de `front/v1.1.2` não tem
  `fault_receipt`, `acceptance_receipt`, rebind/identity nem o fixture evoluído; cada commit foi
  adaptado à estrutura local (fixture HTTP própria, `collect_acceptance` construindo o recibo inline).
- Commits 5, 6, 7, 8, 10 eram declarados dependentes de outros lotes na release; foram portados
  apenas com o que o fix exige, registrando a adaptação na mensagem/arquivos.
- Bookkeeping exclusivo da release (`docs/beesy/patch-series.md`, `.github/beesy-ci-targets/*.txt`)
  ficou de fora.