# MGRSEAT2 — retrabalho do PR #112: cadeira de gestor (assign, leitura multi-board, registro cross-board)

## Resumo

Retrabalho do PR #112 sobre `release/v0.23.5.1`, cobrindo os quatro pontos da revisão do
MGRSEAT1:

1. **Validar o `origin_task_id` antes da mutação** — a checagem existia só depois da escrita, então
   um id inválido deixava a mutação aplicada e devolvia `unknown task` em cima de uma escrita já
   feita.
2. **Falha de registro pós-escrita explícita** — se o comentário de registro no card de origem
   falha, o retorno agora diz que a escrita **já foi aplicada** e não deve ser repetida.
3. **Payload `board` correto** — `board=None` vira `null` no JSON, nunca a string `"None"`.
4. **Provas de cerca reais** — o teste do worker passou a fingerprintar o arquivo do board de
   destino e a lê-lo por `db_path` explícito (sem pin), em vez de reler o próprio board de origem.

Branch local: `front/MGRSEAT2-dev-562d08d9903` (sem push/PR, conforme instrução do runner).

- Base: `562d08dc25b90c1326e0caf21c2199529077aa9b`
- Round 1 (MGRSEAT1 portado): `7aba76f6`
- Round 2 (este retrabalho): `50ccb18e`

```
$ git log --oneline -3
50ccb18e fix(kanban): validate cross-board origin before writing (MGRSEAT2)
7aba76f6 feat(kanban): manager seat assign verb + cross-board audit (MGRSEAT1)
562d08dc CCTRIM1: cap summarizer handoff and stub reproducible tool results (#110)
```

## Cherry-pick do round 1

Origem: `3b464f95dc40dc87ca31bbeda1635f1c0df26ba3`. O clone é **shallow** (`.git/shallow` lista os
dois commits), então `git cherry-pick` não encontrou merge base e marcou conflito add/add nos
quatro arquivos do porte. Resolvido com `git checkout --theirs`, e a identidade com a origem foi
conferida:

```
$ git diff --stat 3b464f95dc40dc87ca31bbeda1635f1c0df26ba3 7aba76f6
(vazio)
```

## Mudanças do round 2

### `tools/kanban_tools.py`

- `_require_cross_board_origin()` agora **valida antes da mutação**: abre `_board(None)` (o board
  da sessão) e exige `kb.get_task(conn, origin)`. Id de destino, id inexistente ou vazio é
  recusado com `Nothing was written.` antes de qualquer `add_comment`/`assign_task`.
- Novo `_record_cross_board_write()`: executa o registro pós-escrita e, em falha, devolve
  `tool_error(..., applied=True, board=..., task_id=..., origin_task_id=...)` com o texto
  `the write WAS ALREADY APPLIED to board=...` e a instrução de **não repetir** a escrita.
  `_handle_comment` e `_handle_assign` propagam esse erro em vez de engolir a falha.
- Novo `_board_label()`: `board=None` permanece `null`; `board=""`/espaços vira `None`; nunca
  `"None"`. `_handle_assign` usa esse helper no payload de sucesso.

### `.github/beesy-ci-targets/kanban-manager-seat.txt`

- Removido `tests/hermes_cli/test_kanban_boards.py` do alvo de CI; restam os três arquivos que
  cobrem o contrato (manager seat, tools e prioridade de caminho de board).

### `tests/tools/test_kanban_manager_seat.py`

Helpers novos: `_board_db()` (`kb.board_dir(slug)/kanban.db`), `_fingerprint()` (sha256 +
`st_mtime_ns`) e `_comments_by_path()` (`kbc.connect(db_path=...)`, sem pin). Provas adicionadas:

| Teste | O que prova |
|---|---|
| `test_manager_seat_comments_across_board_and_records_origin` | comentário cai no destino **e** o card de origem ganha o registro `board=destino tool=kanban_comment target=...` |
| `test_worker_comment_on_other_board_still_refused` (reescrito) | worker não altera o **arquivo** do board de destino (fingerprint) e a leitura por `db_path` explícito continua vazia |
| `test_assign_claimed_card_is_refused_without_mutation` | card `running` com `claim_lock` não é reatribuído; `status`/`claim_lock`/`assignee` intactos |
| `test_list_rejects_malformed_and_oversized_boards` | `../etc` e 9 slugs viram erro de tool, sem traceback e sem criar board em disco |
| `test_assign_origin_from_destination_board_is_refused` | `origin_task_id` de outro board é recusado e o destino não muda |
| `test_assign_cross_board_with_unknown_origin_writes_nothing` | origem inexistente é recusada **antes** da escrita (`Nothing was written`, assignee continua `None`) |
| `test_cross_board_audit_failure_reports_write_already_applied` | falha do registro devolve `applied=True`, `board="destino"`, `task_id`, `origin_task_id` e `ALREADY APPLIED`; a escrita já está no destino |
| `test_assign_same_board_needs_no_origin` (assert novo) | `board` no payload é `None`, não `"None"` |

## Diff contra a base

```
$ git diff --stat 562d08dc
 .github/beesy-ci-targets/kanban-manager-seat.txt |   5 +
 agent/transports/hermes_tools_mcp_server.py      |   2 +-
 tests/tools/test_kanban_manager_seat.py          | 330 +++++++++++++++++++++++
 tools/kanban_tools.py                            | 162 ++++++++++-
 tools/kanban_tools_schemas.py                    |  28 ++
 toolsets.py                                      |   1 +
 6 files changed, 521 insertions(+), 7 deletions(-)
```

Escopo exclusivo do round 2 (sobre `7aba76f6`):

```
$ git diff --stat 7aba76f6
 .github/beesy-ci-targets/kanban-manager-seat.txt |   1 -
 tests/tools/test_kanban_manager_seat.py          | 161 +++++++++++++++++++++-
 tools/kanban_tools.py                            |  53 +++++++-
 3 files changed, 207 insertions(+), 8 deletions(-)
```

Não tocados (por instrução): `tests/hermes_cli/test_kanban_boards.py`,
`hermes_cli/kanban_db_dispatch.py`, `tools/process_registry.py`, textos de schema,
`tests/fixtures/prompt_surface/`, `config.yaml`, hooks e `.github/workflows/**`.

## Testes

Comando canônico, com `HOME` apontando para um diretório descartável (o CI não tem `~/.hermes`;
ver nota de ambiente):

```
$ HOME=<scratch-home> scripts/run_tests.sh \
    tests/tools/test_kanban_manager_seat.py \
    tests/tools/test_kanban_tools.py \
    tests/hermes_cli/test_kanban_board_path_priority.py -q
...
[ 18.2% |    14/~77 | ✓14 | ✗ 0] ✓ tests/hermes_cli/test_kanban_board_path_priority.py (14✓, 4.8s)
[ 33.8% |    26/~77 | ✓26 | ✗ 0] ✓ tests/tools/test_kanban_manager_seat.py (12✓, 21.8s)
[100.0% |    77/~77 | ✓80 | ✗ 0] ✓ tests/tools/test_kanban_tools.py (54✓, 62.2s)

=== Summary: 3 files, 80 tests passed, 0 failed (100% complete) in 62.3s (16 workers) ===
```

| Arquivo | Resultado |
|---|---|
| `tests/tools/test_kanban_manager_seat.py` | 12 passed |
| `tests/tools/test_kanban_tools.py` | 54 passed |
| `tests/hermes_cli/test_kanban_board_path_priority.py` | 14 passed |
| **Total** | **80 passed, 0 failed** |

### Nota de ambiente (artefato do `home_io_guard`)

Com o `HOME` real desta máquina, o run canônico de `tests/tools/test_kanban_tools.py` morre ao
renderizar o traceback de `test_create_respects_auto_subscribe_on_create_false`: o
`tests/home_io_guard.py` recusa o `os.stat` que o pytest faz no próprio código do venv, que fica
sob o `~/.hermes` real (`/home/dev/.hermes/installs/.../test-environment/.../venv/...`). O teste
não tem relação com este PR:

```
$ git diff 562d08dc -- tests/tools/test_kanban_tools.py
(vazio)
```

e as mudanças em `tools/kanban_tools.py` não tocam `_handle_create`/auto-subscribe. Rodando com
`HOME` descartável (equivalente ao runner de CI, sem um `~/.hermes` real), o mesmo arquivo passa
integralmente (54/54). Este é o mesmo artefato já registrado no `result.md` da base (KANBLINT2):
com o `.venv` do próprio checkout ou com `HOME` isolado, todos os arquivos ficam verdes.

## Lint

```
$ scripts/hermes-python -m scripts.code_health.ruff_runner check \
    tools/kanban_tools.py tests/tools/test_kanban_manager_seat.py
All checks passed!
```

`scripts/check` completo continua com falhas **pré-existentes na base** em arquivos que este PR
não toca (ver seção seguinte).

## `scripts/check`

```
$ scripts/check --base 562d08dc
...
scripts/check: 22 checks, FAILED: no-tmp, ruff
```

- `no-tmp`: `docs/beesy/recibos/WKSAFEPATH.md:85` — arquivo inalterado pelo PR.
- `ruff`: 6 erros em `tests/hermes_cli/test_kanban_pr_acceptance_provenance.py`,
  `tests/hermes_cli/test_kanban_worker_safepath.py`, `tests/ops/test_painel_deploy.py` e
  `tests/tools/test_kanban_complete_metadata_schema.py` — todos inalterados pelo PR
  (`git diff 562d08dc -- <esses arquivos>` vazio).
- `health`/`blob-size` verdes com `--base`; sem ele, o clone shallow não tem merge-base.

## Observações

- O pin de dispatcher (`HERMES_KANBAN_TASK`/`HERMES_KANBAN_DB`) continua fechando a cerca: sob pin,
  `board=` resolve para o mesmo DB da sessão, então `_is_cross_board_write()` é falso e o worker
  nunca vira escritor cross-board.
- O registro cross-board é sempre no card de origem (board da sessão), com autor persistido —
  nunca no board de destino.
