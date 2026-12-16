# KANBLINT2 — porte de "card blocked requer tipo + motivo" para release/v0.23.5.1

## Resumo

Portado para a base `release/v0.23.5.1` o contrato do KANBLINT1: um card `blocked` passa a
exigir um `block_kind` tipado **e** um `block_reason` não vazio, em todas as portas de entrada
(kernel, CLI, tool MCP, dashboard e swarm root). O firewall de falhas do dispatcher agora
carimba `needs_input` na mesma linha do `UPDATE`. O caminho de espera por parent continua
intacto: `parents` → `todo` + `dependency_wait`.

Branch local: `front/KANBLINT2-dev-004d5e4bd29` (sem push/PR, conforme instrução do runner).

- Base: `004d5e4a0cd563536559f362dcfe3d91151d8a8a`
- HEAD do porte: `dd9db319d70b4c013ed23abe97fc580db13a04eb`

```
$ git log --oneline 004d5e4a0cd563536559f362dcfe3d91151d8a8a..HEAD
dd9db319d7 KANBLINT2: pass block kind/reason in worktree blocked fixtures
e3c5f17481 KANBLINT1: type the failure-breaker block as needs_input
1152848fa9 KANBLINT1: require a typed kind and reason for blocked cards
```

Origem portada (branch `front/KANBLINT1-dev-c06b9a705a9`):

- `9496dfb16ed4` — policy/kernel/CLI/tool/swarm/testes
- `829eb8f55650` — breaker de falhas carimba `needs_input`

Não portados: `06cfca0890d0` e `295e117df5a2` (apenas `result.md` do KANBLINT1).

## Diff contra a base

```
$ git diff --stat 004d5e4a0cd563536559f362dcfe3d91151d8a8a..HEAD
 hermes_cli/kanban.py                             |   6 +
 hermes_cli/kanban_block_policy.py                |  44 ++++
 hermes_cli/kanban_db.py                          |  20 +-
 hermes_cli/kanban_db_dispatch.py                 |   2 +-
 hermes_cli/kanban_parser.py                      |   7 +-
 hermes_cli/kanban_swarm.py                       |   2 +
 tests/hermes_cli/test_kanban_block_classify.py   |  26 ++-
 tests/hermes_cli/test_kanban_block_reason.py     | 245 +++++++++++++++++++++++
 tests/hermes_cli/test_kanban_blocked_sticky.py   |   4 +-
 tests/hermes_cli/test_kanban_project_worktree.py |   4 +
 tests/plugins/test_kanban_dashboard_plugin.py    |  25 +++
 tools/kanban_tools.py                            |   2 +
 tools/kanban_tools_schemas.py                    |  15 ++
 13 files changed, 385 insertions(+), 17 deletions(-)
```

## Conflitos do cherry-pick e resolução

1. `hermes_cli/kanban_db.py` (imports). Mantida a forma da release
   (`from toolsets import get_toolset_names`), sem o import de `kanban_db_project_link`, e
   adicionado o import da policy:
   `from hermes_cli.kanban_block_policy import (BLOCK_RECURRENCE_LIMIT, VALID_BLOCK_KINDS, require_block_reason, validate_block_requirements)`.
   As constantes locais duplicadas foram removidas do corpo, como no KANBLINT1.
2. `hermes_cli/kanban_db_dispatch.py` (`_record_task_failure`). Preservada a estrutura de
   `else:`/indentação da release e adicionado `block_kind = 'needs_input', ` na mesma linha do
   `UPDATE tasks SET status = 'blocked', ...`.

O restante aplicou limpo (auto-merge): `hermes_cli/kanban.py`, `kanban_parser.py`,
`kanban_swarm.py`, `tools/kanban_tools.py`, `tools/kanban_tools_schemas.py`, testes.

## Contrato implementado

- `hermes_cli/kanban_block_policy.py` (novo): `VALID_BLOCK_KINDS`, `BLOCK_RECURRENCE_LIMIT`,
  `require_block_reason()` e `validate_block_requirements()`.
- `hermes_cli/kanban_db.py`: `create_task(..., block_kind, block_reason)` valida antes de
  inserir; `INSERT` grava `block_kind` e `block_recurrences = 1 if block_kind else 0`; o evento
  `blocked` carrega `{"reason": block_reason, "kind": block_kind, ...}`; `block_task` chama
  `require_block_reason(reason)`.
- `hermes_cli/kanban_db_dispatch.py`: breaker de falhas grava `block_kind = 'needs_input'`.
- `hermes_cli/kanban.py` / `kanban_parser.py`: `--block-kind` e `--block-reason` no `create`;
  `block` rejeita motivo vazio com `_err(..., 2)`.
- `hermes_cli/kanban_swarm.py`: swarm root usa
  `block_kind="dependency"` e
  `block_reason="swarm root anchor: blackboard card that waits for the worker/verifier/synthesizer children"`.
- `tools/kanban_tools.py` / `tools/kanban_tools_schemas.py`: schema e handler do MCP aceitam
  `block_kind` (enum) e `block_reason` (redigido); `ValueError` já vira `tool_error`.
- `plugins/kanban/dashboard/plugin_api.py`: **sem mudança** — `_patch_status` já mapeia
  `ValueError` para HTTP 400 via `_map_errors(400, _StatusRejected, ValueError)`.

## Evidência da reprodução na base vs. HEAD

Script: `create_task(conn, title="t", initial_status="blocked")` (sem kind/motivo), rodado no
worktree da base `004d5e4a0c` com o Python do `.venv` do checkout:

```
# base 004d5e4a0c
{"block_kind": null, "blocked_event": {"actor": "user", "reason": "initial_status", "status": "blocked"}, "status": "blocked"}

# HEAD (portado)
ValueError: initial_status='blocked' requires block_kind in ['capability', 'dependency', 'needs_input', 'transient']
```

## Ratchet de tamanho (arquivos no limite da base)

```
$ wc -l hermes_cli/kanban_db.py hermes_cli/kanban_db_dispatch.py
  4328 hermes_cli/kanban_db.py
  3077 hermes_cli/kanban_db_dispatch.py
```

Ambos permanecem exatamente no limite da base (sem crescimento).

## Testes (`scripts/run_tests.sh`)

Executados com `HERMES_PYTHON=$PWD/.venv/bin/python` (ambiente de teste do checkout, construído
com `python -m pm.build_env --source . --out .venv --group dev --group test`).

| Arquivo | Resultado |
|---|---|
| `tests/hermes_cli/test_kanban_block_reason.py` | 16 passed |
| `tests/hermes_cli/test_kanban_block_classify.py` | 3 passed |
| `tests/hermes_cli/test_kanban_block_kinds.py` | 4 passed |
| `tests/hermes_cli/test_kanban_blocked_sticky.py` | 3 passed |
| `tests/hermes_cli/test_kanban_project_worktree.py` | 5 passed |
| `tests/hermes_cli/test_kanban_core_functionality.py` | 24 passed |
| `tests/hermes_cli/test_kanban_swarm.py` | 5 passed |
| `tests/plugins/test_kanban_dashboard_plugin.py` | 40 passed |
| `tests/gateway/test_session_kanban.py` | 8 passed |
| `tests/tools/test_kanban_tools.py` | 54 passed |

Total: 162 testes passando, 0 falhas.

Notas de ambiente:
- Os primeiros runs usaram o test-env PM sob `~/.hermes/installs/...`; ali o `home_io_guard`
  (`tests/home_io_guard.py`) intercepta o `os.stat`/`linecache` que o pytest faz para formatar
  qualquer traço de falha e mascara o resultado real. Rodar com o `.venv` do próprio checkout
  elimina o artefato; todos os arquivos acima ficam verdes.
- Sob carga alta (`-j 8`) `tests/gateway/test_session_kanban.py` estourou o `--file-timeout`
  padrão de 300s e `tests/tools/test_kanban_tools.py`/dashboard também; reexecutados isolados
  (`-j 1 --file-timeout 900`) passam integralmente (8, 54 e 40 testes).

## `scripts/check --base`

```
$ python scripts/check --base 004d5e4a0cd563536559f362dcfe3d91151d8a8a
...
=== health (ok) ===
code health: 13 files vs 004d5e4a0cd5: 0 blocking, 0 advisory (6.9s)

scripts/check: 22 checks, FAILED: no-tmp, ruff
exit code: 1
```

As duas falhas são **pré-existentes na base**, em arquivos que o porte não toca:

```
$ git diff --stat 004d5e4a0cd563536559f362dcfe3d91151d8a8a..HEAD -- \
    docs/beesy/recibos/WKSAFEPATH.md \
    tests/hermes_cli/test_kanban_pr_acceptance_provenance.py \
    tests/hermes_cli/test_kanban_worker_safepath.py \
    tests/ops/test_painel_deploy.py \
    tests/tools/test_kanban_complete_metadata_schema.py
(vazio)
```

Provado rodando as mesmas checagens no worktree da base `004d5e4a0c`:

```
# no-tmp (base)
docs/beesy/recibos/WKSAFEPATH.md:85: File "/tmp/wsafepath.BDde3W/hermes_bootstrap.py", line 1, in <module>

# ruff (base) — mesmos 6 erros
manual-from-import  tests/hermes_cli/test_kanban_pr_acceptance_provenance.py:177:12
manual-from-import  tests/hermes_cli/test_kanban_pr_acceptance_provenance.py:238:12
subprocess-run-without-check  tests/hermes_cli/test_kanban_worker_safepath.py:56:12
unused-noqa         tests/ops/test_painel_deploy.py:123:40
quoted-annotation   tests/ops/test_painel_deploy.py:154:28
unused-unpacked-variable  tests/tools/test_kanban_complete_metadata_schema.py:79:9
Found 6 errors.
exit code: 1
```

O check `health --base` do porte está verde (0 blocking / 0 advisory). Nenhuma falha nova foi
introduzida.

## Observações

- `plugins/kanban/dashboard/plugin_api.py` já convertia `ValueError` em 400 na release; o teste
  de regressão cobre o comportamento sem precisar de mudança de código.
- `hermes_cli/kanban.py::_cmd_create` já convertia `ValueError` em `_err(...)`; nenhum ajuste
  extra necessário além dos dois flags novos.
- `infra_reason` do dispatcher é f-string com contador (nunca vazio), portanto compatível com a
  nova regra de motivo obrigatório.
