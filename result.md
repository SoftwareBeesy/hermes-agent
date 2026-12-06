# KANBAN-SETTLE — resultado

Branch: `front/KANBAN-SETTLE-dev-9a4a514dd38`
Base: `9a4a514a2937ef472b04293b53bc2d34ee268667` (v0.23.5)
Commit: `0f7d7b8d` — `Kanban: requeue settlement unknown sem condenar o worker (SETTLE)`

Interpreter (venv reutilizada, mesma base 3.14):
`HERMES_PYTHON=/srv/bee-data/dev/bee-runs/KANBAN-CC-REBIND-V235-dev/.venv/bin/python`

## Testes novos — `tests/hermes_cli/test_kanban_settlement_pending.py`

Comando:

```
HERMES_PYTHON=/srv/bee-data/dev/bee-runs/KANBAN-CC-REBIND-V235-dev/.venv/bin/python \
  scripts/run_tests.sh tests/hermes_cli/test_kanban_settlement_pending.py
```

Saída (exit code 0):

```
Discovered 1 test files (~5 tests) under ['tests/hermes_cli/test_kanban_settlement_pending.py']; running with -j 16
[100.0% |     5/~5 | ✓5 | ✗0] ✓ tests/hermes_cli/test_kanban_settlement_pending.py (5✓, 6.8s)

=== Summary: 1 files, 5 tests passed, 0 failed (100% complete) in 6.8s (16 workers) ===
```

Os 5 testes (todos verdes):

1. `test_unknown_receipt_waits_then_settles`
2. `test_unknown_receipt_gives_up_with_neutral_exit`
3. `test_settlement_pending_exit_is_not_a_crash`
4. `test_live_run_in_flight_is_not_convicted`
5. `test_settlement_pending_streak_breaks_after_limit`

## Regressão obrigatória

Comando:

```
HERMES_PYTHON=/srv/bee-data/dev/bee-runs/KANBAN-CC-REBIND-V235-dev/.venv/bin/python \
  scripts/run_tests.sh \
    tests/hermes_cli/test_kanban_worker_exit_trailer.py \
    tests/hermes_cli/test_kanban_worker_owner_wait.py \
    tests/hermes_cli/test_kanban_worker_admission_wait.py \
    tests/hermes_cli/test_kanban_managed_exit_reconciliation.py \
    tests/hermes_cli/test_kanban_managed_worker_loss.py \
    tests/hermes_cli/test_kanban_owner_receipt_reclaim.py \
    tests/agent/test_kanban_turn_recovery.py \
    tests/gateway/test_managed_worker_unknown_status.py \
    tests/gateway/test_unknown_automation_settles.py \
    tests/gateway/test_unknown_receipt_boundaries.py
```

Saída (exit code 0):

```
[  3.2% |     2/~63 | ✓2 | ✗0] ✓ tests/hermes_cli/test_kanban_worker_owner_wait.py (2✓, 1.5s)
[  4.8% |     3/~63 | ✓8 | ✗0] ✓ tests/hermes_cli/test_kanban_managed_exit_reconciliation.py (6✓, 1.7s)
[  7.9% |     5/~63 | ✓10 | ✗ 0] ✓ tests/hermes_cli/test_kanban_worker_admission_wait.py (2✓, 1.8s)
[ 14.3% |     9/~63 | ✓15 | ✗ 0] ✓ tests/hermes_cli/test_kanban_worker_exit_trailer.py (5✓, 13.6s)
[ 19.0% |    12/~63 | ✓18 | ✗ 0] ✓ tests/gateway/test_managed_worker_unknown_status.py (3✓, 21.8s)
[ 22.2% |    14/~63 | ✓21 | ✗ 0] ✓ tests/gateway/test_unknown_receipt_boundaries.py (3✓, 31.5s)
[ 31.7% |    20/~63 | ✓29 | ✗ 0] ✓ tests/gateway/test_unknown_automation_settles.py (8✓, 39.9s)
[ 73.0% |    46/~63 | ✓86 | ✗ 0] ✓ tests/agent/test_kanban_turn_recovery.py (57✓, 52.2s)
[ 87.3% |    55/~63 | ✓99 | ✗ 0] ✓ tests/hermes_cli/test_kanban_managed_worker_loss.py (13✓, 116.8s)
[100.0% |    63/~63 | ✓117 | ✗  0] ✓ tests/hermes_cli/test_kanban_owner_receipt_reclaim.py (18✓, 130.7s)

=== Summary: 10 files, 117 tests passed, 0 failed (100% complete) in 130.8s (16 workers) ===
```

(1 arquivo com testes `platforms('macos')` fica para a lane macOS, como esperado.)

## Patch aplicado

- Arquivo: `/home/dev/bee-briefs/KANBAN-SETTLE.patch`
- sha256: `03ed9520d72e856f00509673d512bffd233c17415c0fe08364a9f675ec56b543`
- Aplicado com `git apply -p1` sem `.rej`; toca exatamente `hermes_cli/kanban_db.py`,
  `hermes_cli/kanban_worker_client.py`, `hermes_cli/kanban_db_dispatch.py`.

`git diff --stat` (base `9a4a514a` → árvore final):

```
 .github/beesy-ci-targets/kanban-dispatch.txt |   2 +
 hermes_cli/kanban_db.py                      |  12 ++++
 hermes_cli/kanban_db_dispatch.py             | 101 +++++++++++++++++++++++++--
 hermes_cli/kanban_worker_client.py           |  47 +++++++++++--
 4 files changed, 151 insertions(+), 11 deletions(-)
```

## Correção sobre o patch (teste 5 expôs)

O patch, como veio, tinha a streak de `settlement_pending` sempre 0: `_settlement_pending_streak`
lia `task_runs` ordenado por `id DESC` enquanto o run **atual ainda estava aberto**
(`outcome IS NULL`), então a primeira linha do tail quebrava o loop e o limite
`_SETTLEMENT_PENDING_FAILURE_LIMIT` nunca disparava — o cartão ciclaria para sempre, contrariando
o próprio desenho ("para nunca ciclar para sempre").

Correção mínima (mantendo o desenho do brief):

- `_settlement_pending_streak` passa a contar só runs **encerrados** (`WHERE ended_at IS NOT NULL`),
  ignorando o run aberto que o sweep está julgando.
- A comparação vira `streak >= _SETTLEMENT_PENDING_FAILURE_LIMIT`, de modo que **6** pendentes
  seguidos são permitidos e o **7º** vira `crashed` de verdade — exatamente o que o teste 5 exige
  ("`_SETTLEMENT_PENDING_FAILURE_LIMIT` runs pendentes seguidos e então mais um `74`").

Evidência empírica antes/depois (probe com `detect_crashed_workers` em sequência):
antes, `streak` era sempre `0` e o 7º run continuava `settlement_pending`; depois, `streak` sobe
`0..6` e o 7º é `crashed` com `consecutive_failures == 1`.

Nenhuma asserção foi afrouxada.

## CI

Adicionado em `.github/beesy-ci-targets/kanban-dispatch.txt`:

```
tests/hermes_cli/test_kanban_settlement_pending.py
```

## Observação de lint (pré-existente ao patch mandatado)

`scripts/check --only health` acusa 3 bloqueios que vêm do patch do brief, não da correção:

- `FILE_LINES` em `hermes_cli/kanban_db.py` (4243 > 4231 em main) e
  `hermes_cli/kanban_db_dispatch.py` (2980 > 2891 em main) — ambos já acima do alvo de 2000;
  o remédio é virar pasta, refactor fora do escopo deste cartão.
- `HX002` em `settlement_wait_budget` (`HERMES_KANBAN_SETTLEMENT_WAIT_S`) — variável de ambiente
  exigida explicitamente pelo brief.

`ruff check` nos arquivos alterados: verde.
