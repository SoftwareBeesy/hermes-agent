# Série de patches da Beesy sobre o Hermes upstream

O runtime da frota **não** puxa a `main` do upstream. Ele roda a release `v0.23.5`
(`a428f5344f777ccafe389c79d5b09384abef1437`) mais os patches desta série, reaplicados
na branch de staging `front/v0.23.5` (hoje `9a4a514a2937ef472b04293b53bc2d34ee268667`).

Regras da série:

- a ordem da tabela é a ordem de aplicação;
- **a linha entra no mesmo PR que carrega o código**, nunca depois;
- o check `beesy-ci` roda os arquivos listados em `.github/beesy-ci-targets/*.txt`,
  um arquivo por patch — o patch novo adiciona o seu e não edita o dos outros.

## Patches

| id | patch | arquivos | commit | base | como verificar |
|---|---|---|---|---|---|
| P-01 | `fix(kanban)`: recusa o contrato placeholder `OWNER/REPO` (no create e no `collect_acceptance`) e cria o rebind sancionado (`kanban edit --completion-contract … --contract-reason …`, evento `contract_rebound`) — porte de `cc06ae455a` (PR #6, aprovado na `main`) | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_db.py`, `hermes_cli/kanban.py`, `hermes_cli/kanban_parser.py`, `tools/kanban_tools_schemas.py`, `tests/hermes_cli/test_kanban_cli.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py` | `d25b1bc6fd7dec9316756c7a018787b70e7c902a` | `front/v0.23.5` (`9a4a514a`) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_pr_acceptance.py tests/hermes_cli/test_kanban_cli.py`; e `validate_contract('owner/repo')` tem de **levantar** `ValueError` |
| P-02 | `chore(runbooks)`: `ops/runbooks/troca-origem*` trazidos da `main` (a9be06ec) para a linha v0.23.5 e instalação fixada no ref de release (`--branch release/v0.23.5.1`, default) — `main` fica como linha de integração (opção B, conselho 06/12) | `ops/runbooks/README.md`, `ops/runbooks/troca-origem.sh`, `ops/runbooks/troca-origem.runbook.yaml`, `ops/runbooks/troca-origem-rollback.sh`, `ops/runbooks/troca-origem-rollback.runbook.yaml`, `tests/ops/test_troca_origem.py`, `.github/beesy-ci-targets/hermes-runbooks.txt` | `6562e18b05316205eeab5a8b401895efecc42e5d` | `front/v0.23.5` (`c2ac311c`) | `python -m pytest -q tests/ops/test_troca_origem.py`; `grep -c 'refs/heads/release/v0.23.5.1' ops/runbooks/troca-origem.sh` ≥ 1 |
| P-03 | `fix(kanban)`: aceita entrega já mergeada quando o repo não declara required_status_checks (rota `merged_no_required_checks`, `required_source=none`) | `hermes_cli/kanban_pr_acceptance.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py`, `.github/beesy-ci-targets/kanban-merged-acceptance.txt` | `PR #32` (o sha do squash-merge em `release/v0.23.5.1` é a referência definitiva; o commit do dev é reescrito no merge) | `release/v0.23.5.1` (`71058b8b51a`) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_pr_acceptance.py`; sonda ao vivo `collect_acceptance("https://github.com/SoftwareBeesy/work-GF-meOffice/pull/302")` com `ok is True` e `required == []` |
| P-04 | `fix(kanban)`: rebind sancionado quando o contrato aponta para PR fechado sem merge (recibo `closed`, não `infra`; rebind único para `metadata.published_pr` do mesmo repo medido verde) | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py`, `.github/beesy-ci-targets/kanban-closed-pr-rebind.txt` | `PR #<n>` (o sha do squash-merge em `release/v0.23.5.1` é a referência definitiva) | `release/v0.23.5.1` (`7bea868f00`) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_pr_acceptance.py`; sonda ao vivo: `pr_state` de um PR fechado devolve `CLOSED` |
| P-05 | `fix(kanban)`: o recibo de aceitação carimba qual login `gh` respondeu (`gh_login`/`gh_identity`: profile, ambient, no-login, unknown) — a isolação por perfil só vale onde o perfil tem login próprio | `hermes_cli/kanban_pr_acceptance.py`, `tests/hermes_cli/test_kanban_pr_acceptance_identity.py`, `.github/beesy-ci-targets/kanban-pr-identity.txt` | empilhado sobre #36 (supersede o #37, que ficou conflitante) — o sha do squash-merge em `release/v0.23.5.1` é a referência definitiva | `release/v0.23.5.1` (`e6754102`, após o #36) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_pr_acceptance_identity.py tests/hermes_cli/test_kanban_pr_acceptance.py` |
| P-06 | `fix(kanban)`: a seção de proveniência do recibo de aceitação entra na rede best-effort (`gh_identity: "unknown"` quando o escopo do perfil não pode ser lido) e as duas tuplas de exceção ganham `RuntimeError`/`ImportError` — o fecho do card nunca estoura por causa do rótulo | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance_provenance.py`, `.github/beesy-ci-targets/kanban-pr-provenance.txt` | empilhado sobre P-05/#39 — o sha do squash-merge em `release/v0.23.5.1` é a referência definitiva | `release/v0.23.5.1` (`acf101dde`, após o P-08) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_pr_acceptance_provenance.py tests/hermes_cli/test_kanban_pr_acceptance.py tests/hermes_cli/test_kanban_pr_acceptance_identity.py` |
| P-07 | `fix(kanban)`: o guard `active_pr` do dispatcher passa a medir o estado real do PR antes de segurar o card — `OPEN` segura, `MERGED`/`CLOSED` libera, e qualquer dúvida (rede, cota, login, resposta estranha) segura (`KANPRSTATE1`, PR #41; mergeado às 22:40Z, antes do `P-06`, que entrou no doc primeiro) | `hermes_cli/kanban_db_dispatch.py`, `.github/beesy-ci-targets/kanprstate1.txt`, `tests/hermes_cli/test_kanban_respawn_guard_pr_state.py`, `tests/hermes_cli/test_kanban_review_lifecycle_complete.py` | `9e4a25f7211c2f97297000a0b050fc1ba80f4a7f` | `release/v0.23.5.1` (`df9824e3`) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_respawn_guard_pr_state.py tests/hermes_cli/test_kanban_review_lifecycle_complete.py`; `test_merged_pr_frees` e `test_closed_pr_frees` são as provas do "libera" |
| P-08 | `fix(kanban)`: o `try` do rebind fica estreito às leituras do `gh` (o bloco de escrita saiu de dentro dele e falha local propaga pelo `write_txn`, em vez de virar recibo `infra`), com teste direto do guard não-PR (`KANREBINDGUARD1`, PR #40) | `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py` | `acf101dded45a5b91dc949f1b2474285e6de6e5a` | `release/v0.23.5.1` (`9e4a25f7`, após o P-07) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_pr_acceptance.py`; `test_rebind_guard_refuses_non_pr_published_pr_before_any_read` e `test_rebind_write_failure_propagates_instead_of_becoming_a_github_receipt` são as provas do guard e do `try` estreito — sem alvo próprio, porque o teste já é alvo de `.github/beesy-ci-targets/kanban-closed-pr-rebind.txt` (e dos demais de aceitação) e um alvo novo repetiria a mesma linha |
| P-09 | `fix(kanban)`: o schema do `kanban_complete` (e o do `kanban_request_review`, que passa a usar o mesmo bloco) declara `properties` no objeto de `metadata` — `published_pr`, `changed_files`, `tests_run`, `commit`, `findings`, `decisions` — mantendo `additionalProperties: true`; objeto sem `properties` deixava a decodificação guiada fechar em `{}` e o `published_pr` nunca chegava ao handler (`classification='missing'` em 9 chamadas) — porte `KANBMETA1` (PR #43, entrou por **merge commit**, não squash; o commit de código é `720c00e01`) | `tools/kanban_tools_schemas.py`, `tests/tools/test_kanban_complete_metadata_schema.py`, `.github/beesy-ci-targets/kanban-complete-metadata.txt` (alvo criado por este patch) | `f94c064dbfb0ac473ebad28a0c57c005924fb19c` | `release/v0.23.5.1` (`fc5a2b60c`, o P-06/#42) | `.venv/bin/python -m pytest -q tests/tools/test_kanban_complete_metadata_schema.py tests/tools/test_kanban_tools.py tests/hermes_cli/test_kanban_pr_acceptance.py` (lista exata do alvo `kanban-complete-metadata.txt`); `test_complete_metadata_declares_published_pr` e `test_published_pr_binds_the_contract` são as provas do schema e do elo com o contrato |
| P-10 | `fix(kanban)`: o import tardio do guard `active_pr` entra **dentro** do `try` de `_pr_state_for_guard` — `ImportError`/`ModuleNotFoundError` (nome ausente no módulo de aceite, ou erro no import do módulo inteiro) viram `None` e o guard segue segurando o card, em vez de escapar da função (`KANPRIMP1`, PR #45) | `hermes_cli/kanban_db_dispatch.py`, `tests/hermes_cli/test_kanban_respawn_guard_pr_state.py` | `1de4237daa2f58f8c7fe96d1e6264fee7062969e` | `release/v0.23.5.1` (`f94c064d`, o merge do #43) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_respawn_guard_pr_state.py tests/hermes_cli/test_kanban_review_lifecycle_complete.py` (lista exata do alvo `kanprstate1.txt`, que já cobre o arquivo tocado — sem alvo próprio); `test_unimportable_acceptance_name_fails_closed` (parametrizado em `pr_state` e `_assignee_profile_home`) e `test_unimportable_acceptance_module_fails_closed` são as provas do import dentro do `try` |
| P-11 | `fix(kanban)`: o recibo de falha/recusa do rebind (`_rebind_dead_contract`) passa a carregar `assignee`/`gh_login`/`gh_identity` pelo **construtor único** `acceptance_receipt()`, o carimbo é best-effort (`stamp_identity`, nunca muda o veredito) e o `detail` só diz `ambient` quando `gh_identity == "ambient"` — identidade não medida é `unknown` | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance_identity.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py`, `.github/beesy-ci-targets/kanban-pr-rebind-stamp.txt` | empilhado sobre P-10 — o sha do squash-merge em `release/v0.23.5.1` é a referência definitiva | `release/v0.23.5.1` (`d2bba3e9`) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_pr_acceptance_identity.py tests/hermes_cli/test_kanban_pr_acceptance.py tests/hermes_cli/test_kanban_pr_acceptance_provenance.py tests/hermes_cli/test_kanban_respawn_guard_pr_state.py` |
| P-12 | `fix(kanban)`: o guard `active_pr` deixa de segurar o PR que o próprio card declara operar (`opera_pr:`, no `body` ou em comentário — o alvo do trabalho não é sondado) e libera após um `unblocked` do operador **estritamente posterior** à menção (só `unblocked` conta; `promoted`/`reclaimed`/`status`/`edited` não são decisão de ninguém) — o resto do guard fica intacto (`KANPRTARGET1`) | `hermes_cli/kanban_db_dispatch.py`, `tests/hermes_cli/test_kanban_respawn_guard_pr_state.py`, `.github/beesy-ci-targets/kanprtarget1.txt`, `docs/beesy/patch-series.md` | `PR #<n>` (o sha do squash-merge em `release/v0.23.5.1` é a referência definitiva) | `release/v0.23.5.1` (`d86682fd215`) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_respawn_guard_pr_state.py tests/hermes_cli/test_kanban_review_lifecycle_complete.py`; `test_declared_target_pr_frees`, `test_operator_unblock_after_mention_frees` e `test_dispatcher_events_after_mention_do_not_free` são as provas do alvo declarado, do re-enfileiro do operador e do escape estreito |
| P-13 | `fix(kanban)`: novo modo de aceite `merged_waived_cancelled_check` (WAIVCANCEL3) — num PR `MERGED` sem `required_status_checks`, dispensa nominal (bloco `waiver` em comentário, autor ≠ assignee, com data e motivo) somada a prova equivalente medida no merge commit (bloco `proof`/`check_proof`: comando + saída + data + `sha`) deixa check(s) `cancelled`/`infra` de fora do bloqueio, exigindo merge commit contido na branch (`behind_by == 0`) e o resto do head verde; `merged_no_required_checks_cancelled_proven` tem precedência e `_NON_BLOCKING` fica intacto | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py`, `docs/beesy/patch-series.md` | `PR #<n>` (o sha do squash-merge em `release/v0.23.5.1` é a referência definitiva) | `release/v0.23.5.1` (`5863e7ba`) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_pr_acceptance.py -k "waived or cancelled or pre_existing"` e `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_pr_acceptance.py -k "merged_no_required_checks or required_check"`; `test_waived_cancelled_check_accepts_with_nominal_waiver_and_proof`, `test_waived_cancelled_check_without_waiver_stays_infra` e `test_waived_never_covers_a_real_failure` são as provas da aceitação, da recusa sem dispensa e da recusa de falha real |
| P-14 | `feat(profiles)`: a pasta do bot nasce do Escopo do SOUL (`## Escopo` com `- suite:`/`- repo:` vira `sectionId`/`sectionName`/`sectionAuto` no `ui_meta["hermes-bots"]`) e `hermes profile sections check [--json] [--fix]` audita a frota; pasta manual nunca é sobrescrita — porte do aprovado #184 (`main` `278c487e`) para a linha que roda | `hermes_cli/profile_sections.py`, `hermes_cli/profile_cmd.py`, `hermes_cli/subcommands/profile.py`, `hermes_cli/profiles.py`, `tui_gateway/methods_profiles.py`, `apps/desktop/src/plugins/hermes-bots/types.ts`, `apps/desktop/src/plugins/hermes-bots/bot-row.tsx`, `apps/desktop/src/plugins/hermes-bots/user-sections.ts`, `tests/hermes_cli/test_profile_sections.py`, `apps/desktop/src/plugins/hermes-bots/user-sections-outside.test.ts`, `.github/beesy-ci-targets/profile-sections.txt`, `docs/beesy/patch-series.md` (alvo `profile-sections.txt` criado por este patch) | `PR #<n>` (o sha do squash-merge em `release/v0.23.5.1` é a referência definitiva) | `release/v0.23.5.1` (`c0e0669`) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_profile_sections.py` e `python3 -c "import hermes_cli.profile_sections"`; `test_new_profile_is_filed_without_a_click` e `test_manual_folder_is_never_overwritten_and_reads_as_outside` são as provas da regra de pasta e da não sobrescrita da escolha manual |

## Já embutidos na staging `front/v0.23.5` (antes da série)

| commit | o que é | como verificar |
|---|---|---|
| `b60081896a` | `beesy-ci` mínimo (`ubuntu-latest`, `uv sync --frozen --group dev`) e os alvos em `.github/beesy-ci-targets/*.txt` | check `beesy-ci` verde no head |
| `9a4a514a` | porte do gate de admissão por RAM livre (RAMADMIT, PR #8) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_memory_guard.py tests/gateway/test_kanban_dispatcher_live_caps.py` |

## BASE112FIX (1.1.2)

Ramo `front/v1.1.2` (base upstream `d8778557d325`), HEAD `front/v1.1.2` @ `dfe07e73c1`. Adaptação
mínima das duas unidades kanban que vinham do lado v0.23.5 e saída dos arquivos de caminho legado.

O ramo tem dois commits: `a7a7c5eefe` (os 64 arquivos do porte sem conflito, BASE112BOOT) e
`dfe07e73c1` (a adaptação de death_cause/drain e a remoção dos caminhos legado, BASE112FIX) — o HEAD
real é `dfe07e73c1b8071f92ebb11c23e3d20e479f8f5d`.

Adaptado (A):

- **death_cause** — a coluna entra no esquema da 1.1.2: `task_runs` em `kanban_db.SCHEMA_SQL`,
  migração aditiva em `kanban_db_connect._TASK_RUN_COLUMNS` e no `_REBUILD_SPECS["task_runs"]`.
  `kanban_db._death_cause_for_run` deriva o rótulo (lendo `started_at`/`last_heartbeat_at` e o
  `metadata.exit_code`) e `_end_run` grava `death_cause` no mesmo `UPDATE`, como no lado v0.23.5.
  `hermes_cli/kanban_death_cause.py` já era idêntico ao de referência.
- **drain** — `DispatchResult.skipped_paused` volta e `_dispatch_once_locked` para o tick antes de
  reclaim/promote/spawn, gravando um evento `dispatch_paused` por transição. O subcomando
  `kanban drain` (`--status`/`--resume`/`--by`/`--reason`/`--json`) entra em `kanban_parser` e o
  handler `_cmd_drain` em `kanban.py` (`_HANDLERS` + ações negadas a filho delegado).
  `hermes_cli/kanban_drain.py` já era idêntico ao de referência.

Removido (B) — duplicado por caminho legado ou que não fecha verde contra a 1.1.2:

- `tools/approval_detection.py` — `hermes_agent/compat/moves.py:79` mapeia
  `tools.approval_detection -> approval.detection.patterns`; a 1.1.2 tem `approval/detection/`.
- `tests/tools/test_approval.py`, `tests/tools/test_approval_sudo_privilege_flags.py` — importam
  `tools.approval`, movido para `approval.gate` (a 1.1.2 tem `tests/approval/test_approval.py`).
- `tests/tools/test_command_scope.py` — importa `tools.process_registry`, movido para
  `terminal_backends.process_registry` (`moves.py:51`).
- `tests/hermes_cli/test_web_perfil_menu.py` + `hermes_cli/web_server_perfil.py` — 23 de 27
  asserções falham contra o servidor web da 1.1.2; o middleware `PerfilGateMiddleware` não tem
  ponto de encaixe em `hermes_cli/web_server.py` sem mexer no fabricante. Vão no lote.

Mudanças com sobreposição parcial (veredito medido na árvore da 1.1.2):

| commit | veredito | o que já existia na base |
|---|---|---|
| `20efc2a05` | **portar** | só o menu por linha (`rowMenu`/`<ContextMenu>` do `profile-switcher.tsx`); `remoteOverrides`, `connectionLabelOf`, `ContextMenu` e `ProfileLaunchContextMenu` já existem na base |
| `7bea868f0` | **portar** | `kanban_pr_acceptance.py` só cobre `closed and not merged`; o caso "merged sem required checks" não existe na 1.1.2 |
| `9a4a514a2` | **adaptar** | a base já tem `MEMORY_GUARD_MB_PER_WORKER = 512` e swap-thrash; falta só o piso de RAM livre (`ADMISSION_MIN_FREE_MIB`) e a leitura de swap |
| `5b7cf6d8e` | **adaptar** | a base já tem `packaged_webapp_dist()` em `hermes_cli/webapp.py:34`; falta o predicado `dashboard_serves_packaged_webapp` e o caminho do dashboard |
| `7fb42a0e5` | **portar** | `owner_absent_infrastructure`/`infra_failures` não existem na 1.1.2 |

Fora da base — exigem lote (não podem sumir em silêncio):

- **Gate de perfil do painel, lado servidor** — `hermes_cli/web_server_perfil.py` + o registro em
  `hermes_cli/web_server.py` (~232/308/463) + `tests/hermes_cli/test_web_perfil_menu.py` adaptado.
  Medido: com o módulo restaurado, `23 failed, 4 passed`; o middleware não é registrado no `app` da
  1.1.2 e o ponto de registro fica em arquivo do fabricante, então não há adaptação só nos nossos
  arquivos. A metade frontend (`web/src/lib/perfil.ts`) está no ramo; sem o servidor, o perfil `dev`
  não é imposto.
- **CMDSCOPE1 (escopo systemd por comando)** — `tools/command_scope` + o teste adaptado para
  `terminal_backends.process_registry`; `tools.command_scope` não existe na 1.1.2.

Parecer da revisão — família `fb-glm`: **APROVADO COM RESSALVAS** (2027-01-02), com as três
ressalvas: o gate de perfil do painel (lado servidor), o CMDSCOPE1 e o HEAD. O parecer completo está
no card `t_8d52f001`.

Resultado do pytest (critério do brief): `164 passed`. O CI `beesy-ci` do HEAD está verde.

```sh
.venv/bin/python -m pytest -q \
  tests/hermes_cli/test_kanban_memory_guard.py \
  tests/ops/test_gateway_restart.py tests/ops/test_oompolicy_continue.py \
  tests/ops/test_troca_origem.py tests/ops/test_painel_deploy.py \
  tests/hermes_cli/test_kanban_death_cause.py tests/hermes_cli/test_kanban_drain.py \
  tests/tools/test_kanban_descendant_scope.py
```
