# P112ACEITE1 — porte das 7 correções de aceitação/rebind do kanban para `front/v1.1.2`

Ramo: `front/P112ACEITE1` (base `7bb5d2011a`, fornecedor Hermes 1.1.2 `d8778557d3`).
Ref de origem: `refs/bee/extra/c40316a5c6a45fa9afd20e39768b77d22f529a29`.
Cada correção entrou como um commit próprio, com teste vermelho→verde.

## Tabela das 7 correções

| Nº | SHA portado | Destino | Commit na 1.1.2 | Arquivo(s) tocado(s) | Prova (vermelho → verde) |
|---|---|---|---|---|---|
| 1 | `d25b1bc6fd` (KANBAN-CC-REBIND, porte de `cc06ae455a`) | portar | `08e7f138a4` | `hermes_cli/{kanban,kanban_db,kanban_parser,kanban_pr_acceptance}.py`, `tools/kanban_tools_schemas.py`, `tests/hermes_cli/{test_kanban_cli,test_kanban_pr_acceptance}.py`, `.github/beesy-ci-targets/kanban-cc-rebind.txt` | vermelho `06:05:28`: **11 failed** em `test_kanban_pr_acceptance.py` + **3 failed** em `test_kanban_cli.py` (`TypeError: edit_task() got an unexpected keyword argument 'completion_contract'`) → verde `06:09:33`–`06:10:34`: **2 files, 38 passed, 0 failed** |
| 2 | `e6754102fe` (KANDEADPR1, P-04) | adaptar à fixture 1.1.2 | `6d4737112c` | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py`, `.github/beesy-ci-targets/kanban-closed-pr-rebind.txt` | vermelho `06:15:32`–`06:17:49`: **6 failed, 23 passed** (`assert 'infra' == 'closed'`) → verde `06:18:13`–`06:20:08`: **1 file, 29 passed** |
| 3 | `f7241d9207` (KANREBINDFAULT1, #38) | portar | `7f0aac3ca5` | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py` | vermelho `06:34:19`–`06:37:38`: **3 failed, 1 passed, 29 deselected** (`KeyError: 'state'`) → verde `06:37:45`–`06:39:56`: **1 file, 33 passed** |
| 4 | `df9824e3eb` (KANIDENT1B, P-05) | portar | `a67b912556` | `hermes_cli/kanban_pr_acceptance.py`, `tests/hermes_cli/test_kanban_pr_acceptance_identity.py` (novo), `.github/beesy-ci-targets/kanban-pr-identity.txt` | vermelho `06:40:35`–`06:41:14`: **4 failed** no arquivo novo de identidade → verde `06:41:45`–`06:46:08`: **2 files, 37 passed** |
| 5 | `acf101dded` (KANREBINDGUARD1, P-08) | portar | `1170f460b8` | `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance.py` | vermelho `06:46:20`–`06:47:00`: **1 failed** (`DID NOT RAISE OSError`), 1 passed → verde `06:47:09`–`06:53:05`: **1 file, 35 passed** |
| 6 | `fc5a2b60ca` (KANPROV1, P-06) | portar | `466094e264` | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance_provenance.py` (novo), `.github/beesy-ci-targets/kanban-pr-provenance.txt` | vermelho `06:53:24`–`06:55:24`: **3 failed** (`RuntimeError` escapando) → verde `06:55:46`–`07:01:20`: **3 files, 42 passed** |
| 7 | `ee098879cb` (KANREBINDSTAMP1, #54) | adaptar | `54937418f5` | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance*.py`, `.github/beesy-ci-targets/kanban-pr-rebind-stamp.txt` | vermelho `07:02:00`–`07:04:14`: **8 failed, 4 passed** → verde `07:04:47`–`07:07:33`: **3 files, 50 passed** |

## Arquivos novos

- `.github/beesy-ci-targets/kanban-cc-rebind.txt`
- `.github/beesy-ci-targets/kanban-closed-pr-rebind.txt`
- `.github/beesy-ci-targets/kanban-pr-identity.txt`
- `.github/beesy-ci-targets/kanban-pr-provenance.txt`
- `.github/beesy-ci-targets/kanban-pr-rebind-stamp.txt`
- `tests/hermes_cli/test_kanban_pr_acceptance_identity.py`
- `tests/hermes_cli/test_kanban_pr_acceptance_provenance.py`

## Arquivos modificados

- `hermes_cli/kanban.py`
- `hermes_cli/kanban_db.py`
- `hermes_cli/kanban_parser.py`
- `hermes_cli/kanban_pr_acceptance.py`
- `hermes_cli/kanban_pr_acceptance_store.py`
- `tools/kanban_tools_schemas.py`
- `tests/hermes_cli/test_kanban_cli.py`
- `tests/hermes_cli/test_kanban_pr_acceptance.py`

`docs/beesy/patch-series.md` **não** foi tocado: as linhas P-04…P-09 já existiam no HEAD da 1.1.2.

## Testes vizinhos da 1.1.2 (sem regressão)

Comando final (após o 7º porte), `2027-01-02 07:07:51`–`07:10:12`:

```
scripts/run_tests.sh tests/hermes_cli/test_kanban_cli.py \
  tests/hermes_cli/test_kanban_db.py tests/hermes_cli/test_kanban_db_init.py \
  tests/hermes_cli/test_kanban_db_repair.py tests/hermes_cli/test_kanban_db_schedule.py -q
=== Summary: 5 files, 98 tests passed, 0 failed, 1 skipped (100% complete) in 131.2s (8 workers) ===
```

- `tests/hermes_cli/test_kanban_pr_acceptance.py` — 35 passed (fim do lote; 29/33/35 conforme o commit).
- `tests/hermes_cli/test_kanban_pr_acceptance_identity.py` — 12 passed.
- `tests/hermes_cli/test_kanban_pr_acceptance_provenance.py` — 3 passed.
- `tests/hermes_cli/test_kanban_cli.py` + `test_kanban_db*.py` — **98 passed, 1 skipped** (skip de plataforma Windows).
- `tests/hermes_cli/test_kanban_parser*.py` — **não existe** na 1.1.2 (verificado por glob); nada a rodar.

## Provas — saídas reais do pytest

### Correção 2 (KANDEADPR1) — vermelho

```
START 2027-01-02 06:15:32
>       assert receipt["classification"] == "closed"
E       AssertionError: assert 'infra' == 'closed'
E         - closed
E         + infra
tests/hermes_cli/test_kanban_pr_acceptance.py:669: AssertionError
=========================== short test summary info ============================
FAILED ...::test_closed_contract_rebinds_once_to_green_successor
FAILED ...::test_closed_contract_rebind_refuses_a_successor_that_is_not_green
FAILED ...::test_closed_contract_rebind_refuses_a_different_repository
FAILED ...::test_closed_contract_rebind_happens_only_once
FAILED ...::test_executable_contract_is_not_freely_repointed
FAILED ...::test_closed_pr_receipt_names_the_dead_contract_not_infra
6 failed, 23 passed in 46.13s
END 2027-01-02 06:17:49
```

Verde:

```
START 2027-01-02 06:18:13
[100.0% |    26/~26 | ✓29 | ✗ 0] ✓ tests/hermes_cli/test_kanban_pr_acceptance.py (29✓, 110.2s)
=== Summary: 1 files, 29 tests passed, 0 failed (100% complete) in 110.3s (8 workers) ===
END 2027-01-02 06:20:08
```

### Correção 3 (KANREBINDFAULT1) — vermelho

```
START 2027-01-02 06:34:19
E       KeyError: 'state'
hermes_cli/kanban_pr_acceptance.py:52: KeyError
=========================== short test summary info ============================
FAILED ...::test_rebind_fault_records_a_classified_receipt_without_raising[auth-auth]
FAILED ...::test_rebind_fault_records_a_classified_receipt_without_raising[api-infra]
FAILED ...::test_rebind_fault_records_a_classified_receipt_without_raising[empty-infra]
3 failed, 1 passed, 29 deselected in 26.86s
END 2027-01-02 06:37:38
```

Verde:

```
START 2027-01-02 06:37:45
[100.0% |    28/~28 | ✓33 | ✗ 0] ✓ tests/hermes_cli/test_kanban_pr_acceptance.py (33✓, 127.1s)
=== Summary: 1 files, 33 tests passed, 0 failed (100% complete) in 127.2s (8 workers) ===
END 2027-01-02 06:39:56
```

### Correção 4 (KANIDENT1B) — vermelho

```
START 2027-01-02 06:40:35
=========================== short test summary info ============================
FAILED ...::test_receipt_states_the_profile_login_when_the_profile_owns_one
FAILED ...::test_receipt_states_the_ambient_login_when_the_profile_has_none
FAILED ...::test_identity_probe_never_changes_the_verdict
FAILED ...::test_receipt_carries_no_secret
4 failed in 14.43s
END 2027-01-02 06:41:14
```

Verde:

```
START 2027-01-02 06:41:45
[ 12.5% |     4/~32 | ✓4 | ✗0] ✓ tests/hermes_cli/test_kanban_pr_acceptance_identity.py (4✓, 65.1s)
[100.0% |    32/~32 | ✓37 | ✗ 0] ✓ tests/hermes_cli/test_kanban_pr_acceptance.py (33✓, 258.5s)
=== Summary: 2 files, 37 tests passed, 0 failed (100% complete) in 258.6s (8 workers) ===
END 2027-01-02 06:46:08
```

### Correção 5 (KANREBINDGUARD1) — vermelho

```
START 2027-01-02 06:46:20
E           Failed: DID NOT RAISE OSError
tests/hermes_cli/test_kanban_pr_acceptance.py:797: Failed
=========================== short test summary info ============================
FAILED ...::test_rebind_write_failure_propagates_instead_of_becoming_a_github_receipt
1 failed, 1 passed, 33 deselected in 19.98s
END 2027-01-02 06:47:00
```

Verde:

```
START 2027-01-02 06:47:09
=== Summary: 1 files, 35 tests passed, 0 failed (100% complete) in 351.5s (8 workers) ===
END 2027-01-02 06:53:05
```

### Correção 6 (KANPROV1) — vermelho

```
START 2027-01-02 06:53:24
tests/hermes_cli/test_kanban_pr_acceptance_provenance.py:170: RuntimeError
=========================== short test summary info ============================
FAILED ...::test_provenance_read_failure_never_escapes_complete_task
FAILED ...::test_runtime_error_in_acceptance_read_is_a_classified_receipt
FAILED ...::test_provenance_read_failure_never_escapes_the_rebind_path
3 failed in 71.81s (0:01:11)
END 2027-01-02 06:55:24
```

Verde:

```
START 2027-01-02 06:55:46
=== Summary: 3 files, 42 tests passed, 0 failed (100% complete) in 327.1s (8 workers) ===
END 2027-01-02 07:01:20
```

### Correção 7 (KANREBINDSTAMP1) — vermelho

```
START 2027-01-02 07:02:00
tests/hermes_cli/test_kanban_pr_acceptance_identity.py:474: AssertionError
=========================== short test summary info ============================
FAILED ...::test_rebind_fault_receipt_carries_the_profile_identity[auth-auth]
FAILED ...::test_rebind_fault_receipt_carries_the_profile_identity[api-infra]
FAILED ...::test_rebind_fault_receipt_never_claims_ambient_without_measuring
FAILED ...::test_rebind_fault_receipt_without_measured_identity_never_says_ambient[auth-auth]
FAILED ...::test_rebind_fault_receipt_without_measured_identity_never_says_ambient[api-infra]
FAILED ...::test_rebind_fault_receipt_reports_no_login_without_assignee
FAILED ...::test_rebind_fault_receipt_reports_no_login_with_profile
FAILED ...::test_rebind_fault_receipts_keep_the_same_keys_as_the_normal_path
8 failed, 4 passed in 28.04s
END 2027-01-02 07:04:14
```

Verde:

```
START 2027-01-02 07:04:47
=== Summary: 3 files, 50 tests passed, 0 failed (100% complete) in 160.2s (8 workers) ===
END 2027-01-02 07:07:33
```

A correção 1 (placeholder/rebind sancionado) tem o vermelho com `11 failed` + `3 failed` em `06:05:28` e verde `38 passed` em `06:09:33`; as saídas completas ficaram na sessão do runner (abaixo o resumo do verde).

## Custos e checagens

- Nenhum `git pull`, merge/rebase remoto, push ou PR foi feito; nenhum `pyproject.toml`/lock tocado; nenhuma dependência instalada.
- `python3 -m py_compile` nos 6 módulos de código alterados: OK.
- `scripts/check` não pôde rodar: exige `ruff 0.15.22` (dev group), ausente no ambiente, e instalar dependência é proibido pelo card. As provas são os pytest acima; `ruff`/`ty` ficam para o CI do PR.
- Custo do run (tempo de teste, wall-clock): vermelhos somam ~2 min; verdes do lote somam ~1 034 s; vizinhos finais 131.2 s; total de testes executados no lote = 50 (aceitação+identidade+proveniência) e 98 (vizinhos) + 1 skip.