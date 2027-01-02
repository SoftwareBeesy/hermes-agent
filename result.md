# P112DESPACHOA — resultado da frente

Porte de 6 commits de `release/v0.23.5.1` para `front/v1.1.2`, na branch `front/P112DESPACHOA`.
Base: `7bb5d2011a` (BASE112DOC). Cada item foi provado com vermelho→verde usando
`scripts/run_tests.sh` (nunca `pytest` puro) e vizinhos rodados no fim.

| ID | Origem (sha) | Status | Commit local | Vermelho (base) | Verde (conserto) |
|---|---|---|---|---|---|
| KBBIRTHP1 | `07f931390c` | portado | `a986773171` | 4 failed, 1 passed | 15 passed, 0 failed (3 de 4 arquivos) + `-k` 4 passed |
| KANPRSTATE1 | `9e4a25f721` | portado | `27f6d1b12a` | 13 errors | 36 passed, 0 failed (2 arquivos) |
| KANPRIMP1 | `1de4237daa` | portado | `7b4acdbe2c` | 3 failed, 13 deselected | 16 passed, 0 failed |
| KANPRTARGET1 | `e6eac3e9c9` | portado | `126bee1593` | 3 failed, 6 passed | 25 passed, 0 failed |
| WKSAFEPATHB | `81e1d5cd76` | **largado** (já presente) | — | n/a | `kanban_db_dispatch.py:2474` |
| KSHADOW1 | `a3557df0b3` | portado (adaptação) | `e746ab423b` | 4 failed | 4 passed, 0 failed |

HEAD final: `e746ab423b` (branch `front/P112DESPACHOA`).

## Por commit

### KBBIRTHP1 — worktree no nascimento (`a986773171`)
- `kanban_db_workspace.py`: `is_git_checkout_root`, `_ensure_git_worktree` booleano, `MaterializedWorktree`,
  `prepare_project_worktree`, `_project_branch_name`, `workspace_path_in_use`, `cleanup_materialized_worktree`.
- `kanban_db.py`: `_resolve_project_link` devolve 5-tupla com `project_repo_missing` e fallback a scratch;
  `create_task` materializa o worktree antes da transação, grava `task_workspace_path`/`task_branch_name`
  e limpa no `sqlite3.IntegrityError`; `_project_branch_name` saiu do módulo.
- Teste novo `tests/hermes_cli/test_kanban_project_worktree.py` (5 testes) e adaptações em
  `test_kanban_project_link.py`, `test_kanban_board_project.py`, `tests/tools/test_kanban_tools.py`.
- Vizinhos: `test_kanban_db.py`, `test_kanban_worktree_isolation.py`, `test_kanban_worktree_teardown.py`,
  `test_kanban_worktree_unicode_path.py`, `test_kanban_decompose_db.py` → 74 passed, 3 skipped, 0 failed.
- Ressonância: `tests/tools/test_kanban_tools.py` completo estoura o teto de 300s por arquivo do runner
  (31 testes passando antes do kill); o alvo `-k test_create_explicit_scratch_ignores_ambient_board_project`
  roda 4 passed em 147.7s.

### KANPRSTATE1 — guard `active_pr` mede o estado do PR (`27f6d1b12a`)
- `kanban_db_respawn_guard.py`: TTLs (300s/86400s/60s), `_PR_STATE_CACHE`, `_reset_pr_state_cache`,
  `_pr_state_for_guard` (fail-closed), SQL `SELECT assignee, last_failure_error`, bloco de `pr_rows`/`pr_urls`
  com handoff antes do probe, teto de probes fail-closed e liberação quando todos os PRs são terminais.
- Dependência criada: `pr_state(url, *, profile_home=None)` em `kanban_pr_acceptance.py` (não existia em 1.1.2).
- Teste novo `tests/hermes_cli/test_kanban_respawn_guard_pr_state.py` (13 testes) e adaptação em
  `test_kanban_review_lifecycle_complete.py` (`kbrg._reset_pr_state_cache()` + stub de `_pr_state_for_guard`).
- Vizinhos: `test_kanban_respawn_guard.py` (2), `test_kanban_pr_acceptance.py` (11) → 13 passed.

### KANPRIMP1 — import tardio dentro do `try` (`7b4acdbe2c`)
- O import `_assignee_profile_home, pr_state` passou para dentro do `try` de `_pr_state_for_guard`, cobrindo
  `ImportError`/`ModuleNotFoundError`.
- Testes: `test_unimportable_acceptance_name_fails_closed` (parametrizado em `pr_state` e
  `_assignee_profile_home`) e `test_unimportable_acceptance_module_fails_closed` (`sys.modules[...] = None`).

### KANPRTARGET1 — alvo declarado e re-queue do operador (`126bee1593`)
- Em 1.1.2 o guard vive em `kanban_db_respawn_guard.py` (não em `kanban_db_dispatch.py`), então o patch foi
  aplicado lá: `_RESPAWN_GUARD_PR_TARGET_MARKER_RE` (`opera_pr:`), liberação por evento `unblocked`
  estritamente após a menção mais nova, e `_normalise_pr_url` / `_pr_target_urls` para excluir do probe o PR
  que o próprio card declara operar.
- Testes: alvo declarado libera sem probe; PR de terceiro continua segurando; `unblocked` antes da menção não
  libera; `promoted/reclaimed/status/edited` não liberam; marcador malformado segue fail-closed.

### WKSAFEPATHB — largado, já presente (sem commit)
- `_worker_argv` em 1.1.2 já devolve `[sys.executable, "-P", "-m", "hermes_cli.kanban_worker_client"]`
  (`hermes_cli/kanban_db_dispatch.py:2474`) e o docstring já cita `-P`/worktree. Nada a portar.

### KSHADOW1 — prune do cwd + aviso de stdlib sombreada (`e746ab423b`)
- `kanban_worker_client.py`: `_drop_cwd_from_sys_path` (remove `""`, `"."` e entradas cujo realpath é o cwd)
  e `sys` promovido ao topo (saiu do bloco de imports tardios).
- `kanban_worker_preflight.py`: `_shadow_collisions`, `shadowed_stdlib_modules`, `warn_shadowed_workspace`
  (comentário idempotente com marcador `<!-- shadow-stdlib: sha1 -->`, nunca recusa o spawn).
- `kanban_db_dispatch.py`: `_default_spawn` chama `warn_shadowed_workspace` logo após `refuse_unresolved_model`.
- Teste novo `tests/hermes_cli/test_kanban_worker_stdlib_shadow.py` (4 testes).
- Vizinhos: `test_kanban_worker_spawn_toolsets.py`, `tests/plugins/test_kanban_model_override.py`,
  `tests/gateway/test_kanban_multiplex_served_profile_parity.py`, `test_kanban_core_functionality.py`
  → 46 passed, 0 failed; `test_kanban_db.py` → 51 passed, 1 skipped.

## Adaptações e decisões

1. **Módulo dividido (KANPRIMP1/KANPRTARGET1):** em 1.1.2 `check_respawn_guard` e as constantes de PR estão
   em `hermes_cli/kanban_db_respawn_guard.py`; o patch foi aplicado lá (dispatch reimporta o guard).
2. **`pr_state` como dependência (KANPRSTATE1):** não existia em 1.1.2; foi portado o mínimo em
   `hermes_cli/kanban_pr_acceptance.py` reutilizando `_api`/`_assignee_profile_home` do próprio módulo.
3. **KSHADOW1 — gate `__main__`:** o prune incondicional no import removia o entry do repo root do
   `sys.path` do pytest quando um teste importa `kanban_worker_client` in-process, quebrando imports de
   `terminal_backends`/`plugins`. O worker real sempre roda como `-m` (`__name__ == "__main__"`), então o
   prune ficou sob esse gate. O teste de unidade chama `_drop_cwd_from_sys_path()` diretamente; o caminho
   `-m` real é coberto por `test_worker_survives_stdlib_shadow_in_cwd`.
4. **Teto de 300s por arquivo:** arquivos grandes (`test_kanban_tools.py`, ~280s) exigem execução com `-k`
   para caber no runner; o verde do commit 1 combina 3 arquivos (15 testes) + o alvo `-k` (4 testes).
5. **Skips esperados:** `platforms('macos')`/`platforms('windows')` são pulados neste host linux; não são falhas.