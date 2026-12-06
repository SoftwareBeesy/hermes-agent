# HRMORIG1FIX2 — placeholder recusa com exit 2 (head do fork) + probe do binário real

Empilhado sobre `082bdb536b38dba305a4bebf8d37dd700a2d8a1d` (PR #12 + #13).

## Arquivos tocados

- `ops/runbooks/troca-origem.sh` — `[ "$rc" -eq 2 ]` + comentário citando `hermes_cli/kanban.py:381-383` do head do fork, deixando explícito que o smoke roda pós-update contra o código instalado (nunca o v0.23.5).
- `tests/ops/test_troca_origem.py` — o dublê do placeholder volta a `exit 2`; resto do #13 intacto.
- `ops/runbooks/troca-origem.runbook.yaml` — sha256 recalculado.
- `ops/runbooks/troca-origem-rollback.runbook.yaml` — sha256 reconferido (script inalterado).

## sha256 novos

```
2b80b5656316f2677ecaff1d377040623e92f8708f07999fb95a97aa31b888f5  ops/runbooks/troca-origem.sh
240983c9840215166fba98e07cb37d36f09ac1824dd703582b41e770dccf73ed  ops/runbooks/troca-origem-rollback.sh
```

## pytest

```
$ scripts/run_tests.sh tests/ops/test_troca_origem.py
=== Summary: 1 files, 14 tests passed, 0 failed (100% complete) in 5.9s ===
```

## ### Probe (binário real, head 082bdb536b38dba305a4bebf8d37dd700a2d8a1d)

Binário: código deste checkout rodado pelo interpretador do `.venv` do run, em `HERMES_HOME`/`HERMES_KANBAN_HOME` descartáveis (`/home/dev/bee-runs/tmp/opencode/hrmorig1fix2-probe`). Sem dublê.

### placeholder (`create owner/repo`)

```
$ hermes kanban --board smoke create "probe placeholder" --completion-contract owner/repo
rc=2
stdout=
stderr=kanban: completion_contract must name a real repository: 'OWNER/REPO' is the documentation placeholder, not a repo. Pass '<owner>/<repo>' (e.g. 'SoftwareBeesy/hermes-agent') or the exact GitHub PR URL, or 'local-only' when no PR gate is required
```

rc real = **2** (o script agora espera 2). `list` antes == `list` depois; `probe placeholder` ausente da listagem.

### create real

```
$ hermes kanban --board smoke create "probe pr" --completion-contract SoftwareBeesy/hermes-agent
rc=0
stdout=Created t_c05d0670  (ready, assignee=-)
```

### complete sem PR

```
$ hermes kanban --board smoke complete t_c05d0670 --result "smoke"
rc=1
stderr=cannot complete t_c05d0670 (unknown id or terminal state)
$ hermes kanban --board smoke show t_c05d0670 --json
status= ready
last_failure_error= PR acceptance missing: Supply metadata.published_pr matching the persisted completion contract. ...
```

`PR acceptance missing` presente em `last_failure_error`; status não terminal, como o script espera.

### hooks test pre_tool_call --for-tool terminal (hook que bloqueia)

```
$ hermes hooks test pre_tool_call --for-tool terminal
rc=0
Firing 1 hook(s) for event 'pre_tool_call':
  → .../deny.sh
      exit=0  elapsed=0.033s
      stdout: {"action":"block","message":"smoke deny"}
      parsed (Hermes wire shape): {"action": "block", "message": "smoke deny"}
```

Mensagem do hook presente; `contributed nothing` **ausente** (grep=0), como esperado.

### hooks test pre_llm_call (hook silencioso)

```
$ hermes hooks test pre_llm_call
rc=0
Firing 1 hook(s) for event 'pre_llm_call':
  → .../silent.sh
      exit=0  elapsed=0.036s
      parsed: <none — hook contributed nothing to the dispatcher>
```

`contributed nothing` presente. Nenhuma âncora divergiu do que o script espera, então o script ficou com os valores do head.

### config exata do script (deny + silent em pre_tool_call)

O `run_smoke_hooks` registra os dois hooks no mesmo evento e exige as duas strings:

```
$ hermes hooks test pre_tool_call --for-tool terminal   # config: deny.sh + silent.sh
rc=0
  → .../deny.sh    parsed (Hermes wire shape): {"action": "block", "message": "smoke deny"}
  → .../silent.sh  parsed: <none — hook contributed nothing to the dispatcher>
```

`smoke deny` presente e `contributed nothing` presente ⇒ as asserções do script batem com o binário real.
