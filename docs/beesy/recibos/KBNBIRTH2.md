# Recibo KBNBIRTH2 — quadros arquivados e refs de branch

## Objetivo

- **A:** quadro arquivado não pode esconder fila viva em `kanban boards list` nem aceitar card novo silenciosamente.
- **B:** ref de branch sempre válida para o git, com escape explícito, e card repetido no mesmo projeto/worktree reusa o card vivo em vez de multiplicar worktrees.

## Entregue

### A — quadros arquivados

- `boards list` inclui quadros arquivados com card vivo por padrão, marcados com `[archived]`.
- Quadro arquivado sem card vivo continua oculto, mas aparece com `--all`.
- Falha de leitura do DB vira `(contagem indisponível)`, nunca `(empty)`, e o quadro não some.
- `create_task` recusa tombstone arquivado com mensagem que nomeia as saídas.
- Escape explícito `--allow-archived` no `kanban create`, com aviso de que o card não será despachado.
- Contexto `--board` também é recusado (não cai silenciosamente para `default`).

### B — refs de branch e dedupe

- `sanitize_branch_name` / `branch_ref_error` / `branch_name_for` geram ref válida para `git check-ref-format --branch` (acentos, `..`, `@{`, `.lock`, espaços, case).
- `prepare_project_worktree` normaliza ref herdada antes de qualquer chamada git; `_ensure_git_worktree` rejeita ref inválida por nome.
- `create_task` reusa card vivo de mesmo título normalizado no mesmo `project_id`/`worktree` dentro da janela (12h por padrão), registrando evento `dedupe`.
- Card bloqueado por falha de workspace é rearmado preservando o erro no histórico (`dedupe_rearm`).
- Janela desligável por `HERMES_KANBAN_DEDUPE=0` / `HERMES_KANBAN_DEDUPE_HOURS`.

## Arquivos

- `hermes_cli/projects_db.py`
- `hermes_cli/kanban_db_workspace.py`
- `hermes_cli/kanban_db.py`
- `hermes_cli/kanban_db_graph.py` (helpers de skills/dedupe extraídos para respeitar `FILE_LINES`/`CC`)
- `hermes_cli/kanban_boards.py`
- `hermes_cli/kanban.py`
- `hermes_cli/kanban_parser.py`
- `tests/hermes_cli/test_kanban_boards_archived.py`
- `tests/hermes_cli/test_kanban_branch_ref.py`
- `tests/hermes_cli/test_kanban_dedupe_worktree.py`
- `.github/beesy-ci-targets/kanban-birth2.txt`

## Verificação

- Novos testes: **3 arquivos, 29 testes, 0 falhas**.
- Regressão existente: `test_kanban_boards.py` (19), `test_kanban_project_worktree.py` (5), `test_kanban_tools.py` (46) — **99 testes passam**.
- Os dois arquivos com exit não-zero (`test_kanban_boards.py` e `test_kanban_tools.py`) falham por `home_io_guard`/teste pré-existente; reproduzido no baseline `bd693be73` via `git stash`, sem relação com esta mudança.
- `python3 scripts/check --only health --base bd693be73da9a0e12b1022c35f5de4512f5194ef`: **ok**.
- Ruff permanece com 1 erro pré-existente em `tests/tools/test_kanban_complete_metadata_schema.py:79` (arquivo não tocado).
