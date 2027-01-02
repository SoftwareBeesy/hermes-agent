# P112DESPACHOB — porte dos 12 consertos de `release/v0.23.5.1` para 1.1.2

## Base e ramo

- Clone: `/srv/bee-data/dev/bee-runs/P112DESPACHOB-dev`, ramo `front/P112DESPACHOB`.
- Base do porte: **`e39724aad2`** (topo do ramo antes dos 12 commits; 1.1.2 já com
  `BASE112FIX`/`BASE112DOC` e o painel H112KANBAN). `git log` do porte vai de
  `a7a7c5eefe` (BASE112) até `HEAD`.
- Origem: `refs/bee/extra/c40316a5c6a45fa9afd20e39768b77d22f529a29` (`release/v0.23.5.1`).
- Comandos proibidos respeitados: sem push/merge/rebase/gh, sem tocar
  `release/*`/`main`/`master`, sem dependências novas, sem editar `pyproject.toml`/lock.
- Testes só por `scripts/run_tests.sh`, com `TMPDIR` sob `/srv/bee-data/tmp/dev`.

## Destino dos 12 commits

| # | origem | destino | commit local | prova (red → green) |
|---|---|---|---|---|
| 1 | `88d1b0e515` KANBLINT2 | portar | `71850e9dcc` | 12 failed → 21 passed |
| 2 | `c2b90824ec` OWNLOST | portar (metade read-pool = largar) | `7b5e31ba45` | 3 failed/1 passed → 4 passed |
| 3 | `29c6f7a824` OWNLOSTTXT1 | portar | `71992072a5` | 1 failed/4 passed → 5 passed |
| 4 | `2898c4b58a` DSPGATE1 | adaptar | `e8fa847f48` | 4 failed + erro de coleta + 3 failed → 20 passed |
| 5 | `117e4dd287` work state antes do body | **depende** | — | feature ausente na 1.1.2 |
| 6 | `e25afa8272` CARDTXT1 | portar | `c7d2d54842` | 2 failed + erro de coleta → 5 passed |
| 7 | `002fb07035` CARDTXT3 | portar | `6c3e3488fe` | 3 failed → 7 passed (2 arquivos) |
| 8 | `50a45ef0eb` KFLAT | portar | `09ebecbe6a` | 14 failed/4 passed → 18 passed |
| 9 | `2d38e51d30` TESTEREAL5B | portar | `71ba52daca` | 3 failed/18 passed → 21 passed |
| 10 | `a4664fe3c6` GWINFRA1 | **depende** | — | símbolos-base ausentes na 1.1.2 |
| 11 | `408dfd20a1` RUNCAUSA | adaptar | `1117eb301e` | 4 failed → 4 passed |
| 12 | `6c2518b60f` janela host_reboot | **largar** (já na base) | — | 9 testes passam |
| + | (pré-existente na base, não é dos 12) | conserto incidental | `1623b4a341` | 2 failed/48 deselected → 2 passed; arquivo inteiro 50 passed |

Diff do porte: **45 arquivos, +2812/−66** (`e39724aad2..HEAD`, já incluindo o conserto
incidental). Nenhum arquivo de teste vizinho precisou de ajuste fora dos arquivos que cada
commit traz.

## Detalhe por commit

1. **`71850e9dcc` KANBLINT2** — card bloqueado exige tipo e motivo. Novo
   `hermes_cli/kanban_block_policy.py` (`require_block_reason`, `validate_block_requirements`);
   `kanban_db.py` (`create_task` com `block_kind`/`block_reason`, `block_task` exige motivo),
   `kanban.py` (`--block-kind`/`--block-reason`, `ValueError` → `_err(..., 2)`),
   `kanban_swarm.py` (raiz `block_kind="dependency"`), `tools/kanban_tools.py` + schemas,
   dispatch grava `block_kind='needs_input'` no breaker. Testes:
   `test_kanban_block_reason.py` (novo), `test_kanban_block_classify.py`,
   `test_kanban_blocked_sticky.py`, `tests/plugins/test_kanban_dashboard_plugin.py`.
2. **`7b5e31ba45` OWNLOST** — worker que perde o dono sai 74
   (`KANBAN_OWNER_LOST_EXIT_CODE`/`KANBAN_OWNER_LOST_MARKER`), dispatcher reenfileira sem
   falhar o card; `kanban_worker_client.py` com `_OwnerLost`/`_owner_lost` e retry de
   `EOFError`. A metade de métricas do pool de leitura já existia na 1.1.2
   (`read_pool_stats`, `_maybe_log_stats`, `_READ_POOL_MAX=8`) → largar.
3. **`71992072a5` OWNLOSTTXT1** — quando o log do worker é ilegível o aviso cita o código 74
   em vez de "worker log unreadable". Teste novo em `tests/hermes_cli/`.
4. **`e8fa847f48` DSPGATE1** — adaptado: recibo de aceite não vira bloqueio de credencial
   (`kanban_db_respawn_guard.py`: `_RESPAWN_BLOCKER_RE` mais estrito, `_ACCEPTANCE_RECEIPT_RE`,
   `_acceptance_receipt_class`), assignee desconhecido recusado no create
   (`hermes_cli/kanban_assignee.py` + `external_assignees` em `config_defaults.py` com linha
   de doc, `kanban.py`, `_handle_create` em `tools/kanban_tools.py`) e o aviso de supressão
   nomeia os cards (`_SUPPRESSION_IDS_PER_REASON = 5` + `describe_suppression`). Testes
   `test_kanban_assignee_validation.py`, `test_kanban_respawn_guard_receipt.py`,
   `tests/gateway/test_kanban_suppression_notice.py`; `tests/tools/test_kanban_tools.py`
   60 passed com `--file-timeout 1800`. CI: `.github/beesy-ci-targets/kanban-dspgate1.txt`.
5. **`117e4dd287`** — **depende**: o conserto reordena "estado de trabalho" antes do body no
   `build_worker_context`, mas a 1.1.2 não tem a feature (`_ctx_work_state`,
   `kanban_work_state`) — o body é embutido no `_ctx_header`. Reordenar o que não existe não
   tem efeito; o commit inteiro (teste + docs) ficaria medindo uma seção inexistente.
6. **`c7d2d54842` CARDTXT1** — aviso NOME/ENTREGA (D-065) no create. Novo
   `hermes_cli/card_texto.py`, fixture `cardtxt1-casos.json`, `test_card_texto.py` e
   `tests/tools/test_kanban_create_aviso_texto.py`; `kanban.py` (`aviso_texto`, `try/except`),
   `tools/kanban_tools.py` (`_aviso_texto_do_card`). CI: `cardtxt1.txt`.
7. **`6c3e3488fe` CARDTXT3** — régua ENTREGA: título markdown (até 3 `#`, `-`, `*`, `_`, `>`,
   espaços e ênfase) e "o que fica pronto"/"Entrega." contam como rótulo; `entrega` solta no
   meio do texto e título de nível 4 continuam avisando. Fixture com 12 casos
   (`cardtxt3-bom-titulo-markdown` 63/63, `cardtxt3-ruim-entrega-solta` 49/49); o detector é
   chamado dentro de `try/except Exception` (card já criado, exit code intacto). CI:
   `cardtxt3.txt`.
8. **`09ebecbe6a` KFLAT** — gate sombra do teste-real no `complete_task` (bloco de 544 linhas
   do upstream, diário em `teste-real`, nunca recusa). Imports `hashlib`, `importlib.util`,
   `threading`, `Literal`; hook após `acceptance is False` e gravação do veredito só depois do
   append do evento `completed` (pós-commit); `_main_db_file` de `kanban_db_connect`.
   `tests/hermes_cli/test_teste_real_gate.py` verbatim (18 testes). CI: `kflat.txt`.
9. **`71ba52daca` TESTEREAL5B** — motivo `passa_sem_producao`; throttle de ausência usa
   `.get(chave)` com `None` = nunca avisou (boot recém-ligado não engole o primeiro aviso).
   3 testes novos (tabela de motivos fechada incl. `bloqueio` →
   `bloqueio_pendente_de_autorizacao`, relógio zerado). CI: `teste-real-motivo.txt`.
10. **`a4664fe3c6` GWINFRA1** — **depende**: o conserto ancora a checagem de infraestrutura no
    run contabilizado, mas `owner_absent_infrastructure`,
    `owner_stalled_infrastructure` e a contabilidade `engine_stopped` de worker morto não
    existem na 1.1.2 (divergência de 138 commits; diff de dispatch de 926 linhas). Portar
    exigiria trazer a feature inteira, não o conserto.
11. **`1117eb301e` RUNCAUSA** — adaptado (death-cause/drain já existiam via `BASE112FIX`):
    `Run.death_cause` + `from_row`; `_death_cause_for_run` aceita
    `exit_code`/`exit_kind`/`interrupt_cause` (parâmetro vence metadado); `_end_run` repassa;
    varredura de worker morto no dispatch passa `exit_code`/`exit_kind`;
    `kanban_output.py` expõe `death_cause`; `kanban.py` imprime `death:` em `show`/`runs`;
    `kanban_db_context.py` ganha `_ctx_death_age`/`_ctx_death_line` em `_ctx_prior_attempts`.
    `tests/hermes_cli/test_kanban_death_cause_context.py` (4 testes). CI: `run-diz-causa.txt`.
    Vizinhos: 5 arquivos, 83 passed.
12. **`6c2518b60f` janela do host_reboot** — **largar**: a 1.1.2 já mede a janela de 600 s a
    partir do último heartbeat antes do boot (`last_alive_at` em `derive_death_cause`,
    `_HOST_REBOOT_WINDOW_SECONDS`, `_death_cause_for_run` lendo `last_heartbeat_at`,
    `kanban_db.py:1832–1853`), com os testes `test_host_reboot_uses_last_alive_when_reclaim_arrives_late`,
    `test_host_reboot_not_claimed_when_the_worker_died_hours_before_boot`,
    `test_heartbeat_after_boot_is_ignored_and_reclaim_anchors_the_window` e a precedência
    parametrizada — 9 testes passam (`-k 'host_reboot or last_heartbeat'`).

## Conserto incidental na base (não é dos 12)

`1623b4a341` — a leitura do board faz `MAX(created_at)` por task para `kind='blocked'` sem
índice que cobrisse o filtro; o planner varria `idx_events_task` e o custo da leitura crescia
com o histórico de heartbeats. Índice parcial `idx_events_blocked` em
`(task_id, created_at) WHERE kind = 'blocked'` (mesmo formato de
`idx_events_non_heartbeat`), criado no `SCHEMA_SQL`, na migração aditiva depois do rebuild
legado e listado em `_REBUILD_SPECS`.

Prova: `test_board_read_cost_does_not_grow_with_heartbeat_history` media
`(steps_before, steps_after) = (200, 20200)` após 5.000 heartbeats; com o índice, `steps_after =
0`. Red (stash dos 2 fontes): `2 failed, 48 deselected`; green: `2 passed`; arquivo inteiro
depois: **50 passed, 0 failed** (`--file-timeout 2400`).

## Estado final

- `scripts/run_tests.sh` verdes: dashboard 50/50, gate teste-real 21/21, `test_kanban_db_init`,
  `test_kanban_db_repair`, `test_kanban_diagnostics` 14/14, death-cause
  (host_reboot/last_heartbeat) 9/9.
- Sem push, sem merge, sem troca de ramo; commits só em `front/P112DESPACHOB`.