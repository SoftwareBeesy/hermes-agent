# KANPRHOSTID1 — o guard `active_pr` mede o PR com a identidade do host quando o perfil dono não tem login

## Estado

- HEAD do clone = `a53924b642fbc7d16c0a36d26a4ed165aa3300b4` (base `release/v0.23.5.1`, branch `front/KANPRHOSTID1-dev-a53924bf01b`). Confere com a base travada do brief.
- Python de teste construído no clone (`.venv`) a partir do lock (`.venv/bin/python`).

## Decisão registrada

O fallback de identidade é **estreito**, como travado: só `_GateAuthError` (e sua subclasse
`_GateGhRefusedError`) da leitura com a identidade do perfil dono dispara **uma** releitura com
`profile_home=None` (login de leitura do próprio processo/host). Transporte (`CalledProcessError`/
`HTTPError`), timeout, `KeyError`, `ValueError`, falha do import tardio e resposta incompleta
seguem virando `None` **sem** segunda chamada. Perfil não resolvível (`_assignee_profile_home`
levantando) também vira `None` **sem** fallback. Nenhuma credencial é copiada para o perfil, nenhum
token é criado, `GH_CONFIG_DIR` não entra no caminho do guard.

Na cauda de `check_respawn_guard`, "não consegui medir" deixa de se passar por "PR aberto":
pelo menos um `OPEN` → `active_pr`; todos `MERGED`/`CLOSED` → `None` (libera); nenhum `OPEN` e ao
menos um `None` → `active_pr_nao_medido`; e o estouro de `_RESPAWN_GUARD_PR_PROBE_LIMIT` (nada foi
medido) → `active_pr_nao_medido`. `active_pr_nao_medido` nunca libera; muda só o rótulo do evento.

Observação de escopo: além das duas provas de handoff (`pull/44`), o teste
`test_active_pr_guard_skipped_for_review_lane_but_defers_ready_lane` (que mede `pull/123`) também
tinha asserções de `active_pr` sobre um PR não mensurável. Como a regra é "mudar só as asserções
que mudam de rótulo", as duas asserções desse teste (no valor de retorno e no evento
`respawn_guarded`) passaram a `active_pr_nao_medido`. O perfil (`worker`/`dev`/`closer`) não
resolve nesses testes (`_assignee_profile_home` levanta `_GateAuthError`), então o guard **não**
tenta identidade nenhuma: as provas continuam sem rede, confirmado por
`_assignee_profile_home('dev')` levantando `_GateAuthError` num `HERMES_HOME` temporário.

## `git diff --stat` do delta

```
 .github/beesy-ci-targets/kanprhostid1.txt          |   6 +
 docs/beesy/patch-series.md                         |   1 +
 hermes_cli/kanban_db_dispatch.py                   |  53 ++++++---
 .../test_kanban_respawn_guard_pr_state.py          | 121 ++++++++++++++++++++-
 tests/hermes_cli/test_kanban_review_lifecycle.py   |  18 +--
 website/docs/user-guide/features/kanban.md         |   3 +-
 6 files changed, 173 insertions(+), 29 deletions(-)
```

## Prova

Comando (os três arquivos vizinhos do delta):

```
.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_respawn_guard_pr_state.py tests/hermes_cli/test_kanban_review_lifecycle.py tests/hermes_cli/test_kanban_review_lifecycle_complete.py
```

Saída:

```
........................................................................ [ 87%]
..........                                                               [100%]
82 passed in 1513.06s (0:25:13)
EXIT=0
```

(82 testes verdes nos três arquivos, incluindo os 7 casos novos do guard; o tempo alto é a carga do
host no momento da execução.)

## Desfechos

Os seis cenários do aceite estão provados em `tests/hermes_cli/test_kanban_respawn_guard_pr_state.py`:

- **perfil sem login + PR mergeado → solta** — `test_profile_without_login_then_host_read_merged_frees`
  (duas chamadas: perfil, depois host; `check_respawn_guard(...) is None`).
- **perfil sem login + PR aberto → segura** — `test_profile_without_login_then_host_read_open_holds`
  (host lê `OPEN`; retorna `"active_pr"`).
- **consulta indisponível → segura com motivo novo** — `test_identity_failure_on_both_reads_holds_as_unmeasured`
  (as duas chamadas levantam `_GateAuthError`; retorna `"active_pr_nao_medido"`, as duas chamadas feitas).
- **transporte quebrado não ganha segunda chamada** — `test_transport_failure_gets_no_second_call`
  (parametrizado em `subprocess.CalledProcessError(502, "gh")` e `TimeoutError`; uma chamada só).
- **perfil não resolvível não ganha fallback** — `test_unresolvable_profile_never_probes`
  (`_assignee_profile_home` levanta; zero chamadas a `pr_state`).
- **um aberto e um não medido** — `test_one_open_one_unmeasured_holds_as_active_pr` (retorna `"active_pr"`).

A regra de rótulo na cauda do guard também é exercitada pelos testes já existentes atualizados para
`"active_pr_nao_medido"` (`test_unmeasured_pr_holds`, os 4 casos de `test_raising_probe_never_escapes`,
`test_probe_cap_fails_closed`, `test_unimportable_acceptance_name_fails_closed`,
`test_unimportable_acceptance_module_fails_closed`), e pelos `OPEN` que continuam `"active_pr"`.

## Arquivos

- `hermes_cli/kanban_db_dispatch.py` — fallback de identidade em `_pr_state_for_guard`, motivo
  `active_pr_nao_medido` na cauda de `check_respawn_guard`, docstrings atualizadas.
- `tests/hermes_cli/test_kanban_respawn_guard_pr_state.py` — asserções de "não medido" trocadas para
  o motivo novo + 7 casos novos.
- `tests/hermes_cli/test_kanban_review_lifecycle.py` — asserções de `active_pr` sobre PR não
  mensurável trocadas para `active_pr_nao_medido` (duas provas de handoff `pull/44` + a prova de
  review-lane `pull/123`).
- `.github/beesy-ci-targets/kanprhostid1.txt` — alvo novo (conteúdo literal do brief).
- `website/docs/user-guide/features/kanban.md` — duas frases (fallback de identidade + motivo).
- `docs/beesy/patch-series.md` — linha P-15.

Fora do escopo: nada precisou ser tocado fora da lista.
