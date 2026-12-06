# KANBAN-SETTLE3 — resultado

## O que mudou

- `hermes_cli/kanban_worker_env.py`: `HERMES_KANBAN_SETTLEMENT_WAIT_S` entrou na lista branca
  `_HOST_NAMES`, no mesmo regime do busy timeout (tuning de host, não identidade de tarefa). O
  filtro continua por nome exato — identidade (`HERMES_KANBAN_TASK`/`RUN_ID`/`CLAIM_LOCK`) segue
  removida.
- `hermes_cli/kanban_worker_client.py`: o waiver `health: allow HX002` e o comentário de retenção
  em `_submit` agora dizem a verdade (o knob é preservado pela lista branca de host e pela
  retenção do `_submit`; o resto continua scrubado).
- `tests/hermes_cli/test_kanban_worker_env.py`: novo caso — preserva o knob e os knobs de host
  irmãos, remove identidade e `OPENAI_API_KEY`.
- `tests/hermes_cli/test_kanban_settlement_pending.py`: casos de fallback `'abc'`, `''`, `'-5'`
  → 30.0 e `'2.5'` → 2.5 (F2). Testes existentes intactos.
- `.github/beesy-ci-targets/kanban-settle-knob.txt`: alvo de CI próprio.

## Evidência

Comando exato:

```
HERMES_PYTHON=/srv/bee-data/dev/bee-runs/KANBAN-CC-REBIND-V235-dev/.venv/bin/python \
  scripts/run_tests.sh tests/hermes_cli/test_kanban_worker_env.py tests/hermes_cli/test_kanban_settlement_pending.py
```

Saída (resumo):

```
▶ not activated — using HERMES_PYTHON: /srv/bee-data/dev/bee-runs/KANBAN-CC-REBIND-V235-dev/.venv/bin/python
▶ running per-file parallel test suite via run_tests_parallel.py
[ 33.3% |     5/~15 | ✓5 | ✗0] ✓ tests/hermes_cli/test_kanban_worker_env.py (5✓, 3.2s)
[100.0% |    15/~15 | ✓17 | ✗ 0] ✓ tests/hermes_cli/test_kanban_settlement_pending.py (12✓, 18.2s)
=== Summary: 2 files, 17 tests passed, 0 failed (100% complete) in 18.2s (16 workers) ===
```

Exit code: `0`

`git rev-parse HEAD`:

```
75e8b90f5f55516033736e34aebaaca6118d3369
```

Diff final (`git diff --stat 45e7e8597a4524977a1c404d3ff99c52d0d99b92 HEAD`):

```
 .github/beesy-ci-targets/kanban-settle-knob.txt    |  5 +++++
 hermes_cli/kanban_worker_client.py                 |  5 +++--
 hermes_cli/kanban_worker_env.py                    |  5 ++++-
 tests/hermes_cli/test_kanban_settlement_pending.py | 12 ++++++++++++
 tests/hermes_cli/test_kanban_worker_env.py         | 12 ++++++++++++
 5 files changed, 36 insertions(+), 3 deletions(-)
```
