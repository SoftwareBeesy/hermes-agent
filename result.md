# KANBLINT1 — card `blocked` exige tipo e motivo

## Entrega

- Clone: `/srv/bee-data/dev/bee-runs/KANBLINT1-dev`
- Branch: `front/KANBLINT1-dev-c06b9a705a9`
- Base: `c06b9a7901285e5ee7aceb302bd0d340ab3fcd7f`
- Commit de código: `9496dfb16ed4d39c08f0ea4b89fcf3d86e46a9dd`
- Sem push/merge/PR (harness publica).

`git diff --stat` do commit de código:

```
 hermes_cli/kanban.py                           |   6 +
 hermes_cli/kanban_block_policy.py              |  44 +++++ (novo)
 hermes_cli/kanban_db.py                        |  20 +--
 hermes_cli/kanban_parser.py                    |   7 +-
 hermes_cli/kanban_swarm.py                     |   2 +
 tests/hermes_cli/test_kanban_block_reason.py   | 217 +++++++++ (novo)
 tests/hermes_cli/test_kanban_blocked_sticky.py |   4 +-
 tests/plugins/test_kanban_dashboard_plugin.py  |  25 +++
 tools/kanban_tools.py                          |   2 +
 tools/kanban_tools_schemas.py                  |  15 ++
 10 files changed, 330 insertions(+), 12 deletions(-)
```

## O que mudou

- `create_task(initial_status="blocked")` agora exige `block_kind` em
  `{dependency, needs_input, capability, transient}` e `block_reason` não vazio;
  grava `block_kind`/`block_recurrences=1` no INSERT e o evento `blocked` com
  `{"reason": <motivo>, "kind": <tipo>, status, actor}` — sem o literal
  `initial_status`. `block_kind`/`block_reason` sem `blocked` viram `ValueError`.
- `block_task` exige motivo não vazio em toda transição (inclusive classificação
  in-place do card que o failure breaker deixou sem tipo). Assinatura, retorno
  `bool` e `_route_block` preservados; `kind` continua opcional.
- Política em `hermes_cli/kanban_block_policy.py` (constantes + validadores),
  importada pelo kernel; `kanban_db.py` continua com **4289 linhas** (cap do
  ratchet) movendo as constantes para o módulo novo.
- Superfícies: CLI `create --block-kind/--block-reason`; `block` reusa a
  mensagem do kernel (`kb.require_block_reason`) antes de tocar o banco; schema e
  handler do `kanban_create`; root do swarm com `dependency` + motivo de âncora;
  PATCH do dashboard já mapeia `ValueError` -> 400 (regressão testada, sem 500).
- Card que espera pai aberto continua `parents` -> `todo` + `dependency_wait`.

## Decisões (headless)

- Dashboard: **não** expandi `CreateTaskBody` com `initial_status`/`block_kind`/
  `block_reason`. O contrato do brief para o dashboard é não devolver 500; o
  caminho PATCH já mapeia `ValueError` para 400 e o bulk captura por id. Expor
  criação bloqueada no dashboard seria superfície nova, fora do diff pedido.
- Guard do CLI `block` fica antes de abrir conexão (evita comentário/escrita
  parcial) reusando o texto do kernel, sem duplicar mensagem.
- `kanban_db.py`: colunas `block_kind`/`block_recurrences` entram no INSERT
  existente (sem UPDATE extra); orçamento de linhas compensado movendo as
  constantes para o módulo de política.

## Divergências medidas vs. brief

- `tests/hermes_cli/test_kanban_project_worktree.py` **não existe** na base
  (`git ls-files` vazio). O único teste que criava `initial_status="blocked"` é
  `tests/hermes_cli/test_kanban_blocked_sticky.py:161`; foi atualizado com
  `block_kind`/`block_reason`. Nenhum outro `create_task(...blocked)` em `tests/`.
- Linhas citadas do brief batem em substância (ex.: `block_task` na base em
  `:3182`, `reason is required` só em outra função ~`:3473`), com deslocamento
  de poucas linhas após edições.
- `scripts/check --base ...` sai **1** por duas falhas **pré-existentes** em
  arquivos não tocados: `no-tmp` (`docs/beesy/recibos/BBTUI1/RECIBO.md`) e
  `desktop-design-tokens` (`portal-sidebar.css:81` + `DESIGN.md` stale). `git
  diff --quiet HEAD` nesses caminhos confirma que estão idênticos à base; o
  check `health` passa (0 blocking, 0 advisory).
- `tests/gateway/test_session_kanban.py::test_real_dispatcher_lifecycle[*]`
  falha por `RuntimeError: gateway session bootstrap control listener
  unavailable` **também na base** (worktree detached de `c06b9a79`, mesmo erro),
  logo é limitação do host/sandbox, não do diff de kanban.

## Reprodução do defeito na base (`c06b9a79`)

```
status= blocked block_kind= None payload= {'reason': 'initial_status', 'status': 'blocked', 'actor': 'user'}
```

## Evidência de testes

Interpreter: `/srv/bee-data/dev/bee-runs/PAINELDEPH-dev/.venv/bin/python`
(`HERMES_PYTHON`), sempre `scripts/run_tests.sh`.

- `tests/hermes_cli/test_kanban_block_reason.py`: **15 passed**, 0 failed.
- Suítes `hermes_cli` tocadas (11 arquivos: novo, blocked_sticky,
  block_classify, block_kinds, core_functionality, review_lifecycle_complete,
  review_surfaces, respawn_guard, worker_exit_trailer, pr_acceptance, swarm):
  **115 passed**, 0 failed (`-j 4 --file-timeout 900`).
- `tests/tools/test_kanban_tools.py`: **58 passed**, 0 failed (`-j 1`).
- Demais `tests/tools/test_kanban*.py` (10 arquivos): **54 passed**, 0 failed.
- `tests/plugins/test_kanban_dashboard_plugin.py`: **43 passed**, 0 failed
  (`-j 1`; inclui `test_patch_blocked_without_reason_is_4xx_and_keeps_status`).
- `tests/gateway/test_session_kanban.py`: 3 passed; 5 `test_real_dispatcher_
  lifecycle[*]` falham no bootstrap do gateway — reproduzido na base (acima).

`scripts/check --base c06b9a7901285e5ee7aceb302bd0d340ab3fcd7f`: **exit 1**
somente pelas duas falhas pré-existentes listadas; `health`: 0 blocking.
