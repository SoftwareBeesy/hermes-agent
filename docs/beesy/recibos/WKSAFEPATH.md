# WKSAFEPATH — recibo

## Diagnóstico (fechado no brief, não reaberto)

O worker do kanban é lançado como `[sys.executable, "-m", "hermes_cli.kanban_worker_client"]`
com `cwd=workspace`. Sob `-m`, o CPython coloca o **cwd** em `sys.path[0]`. Quando o workspace é
um worktree do próprio `hermes-agent`, o `hermes_bootstrap.py` do worktree sombreia o do install
pinado por `pin_hermes_tree_on_pythonpath()`, resolve `_root` para o worktree, não acha
`installs/<sha256(worktree)>` e o worker morre em `NoCommittedEnvironment` (`exit_code: 1`).

## Conserto

`hermes_cli/kanban_db_dispatch.py::_worker_argv` passa a montar
`[sys.executable, "-P", "-m", "hermes_cli.kanban_worker_client"]`. `-P` (`PYTHONSAFEPATH`) remove
o cwd de `sys.path` sem tocar no `cwd=workspace` nem no `TERMINAL_CWD=workspace` (as file tools
dependem disso). `_restart_safe_worker_argv` só herda o novo argv.

Testes existentes atualizados para **exigir** `-P` (contrato do spawn) e novo
`tests/hermes_cli/test_kanban_worker_safepath.py` (argv + comportamental com subprocesso real).
Alvo de CI: `.github/beesy-ci-targets/kanban-worker-safepath.txt`.

Commit do conserto: `9ce16da028fb2945298ce228cfa4075d37d2e158`.

## Aceite

### `uv sync --frozen --group dev`

```
$ uv sync --frozen --group dev
...
 + websockets==15.0.1
EXIT=0
```

### pytest (tudo verde)

```
$ .venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_worker_safepath.py \
    tests/hermes_cli/test_kanban_gateway_restart_handoff.py \
    tests/plugins/test_kanban_model_override.py \
    tests/hermes_cli/test_kanban_db.py
78 passed, 1 skipped in 81.66s (0:01:21)
EXIT=0
```

Testes tocados que completam o alvo de CI (também verdes):

```
$ .venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_worker_spawn_toolsets.py \
    tests/hermes_cli/test_kanban_core_functionality.py \
    tests/gateway/test_kanban_multiplex_served_profile_parity.py
31 passed in 37.58s
EXIT=0
```

### Vermelho → verde (com `-P` retirado do argv)

```
$ .venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_worker_safepath.py
F.
...
E       AssertionError: assert '/srv/.../.venv/bin/python' == '-P'
FAILED tests/hermes_cli/test_kanban_worker_safepath.py::test_worker_argv_puts_safepath_before_module_flag
1 failed, 1 passed in 1.11s
EXIT=1
```

Com o `-P` de volta:

```
$ .venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_worker_safepath.py
..                                                                       [100%]
2 passed in 1.01s
EXIT=0
```

### Reprodução do bug real dentro da árvore do run

Diretório com `hermes_bootstrap.py` falso que levanta `RuntimeError`; `cwd` = esse diretório:

```
$ .venv/bin/python -c "import hermes_bootstrap"
Traceback (most recent call last):
  File "<string>", line 1, in <module>
  File "/tmp/wsafepath.BDde3W/hermes_bootstrap.py", line 1, in <module>
    raise RuntimeError("shadow bootstrap do cwd")
RuntimeError: shadow bootstrap do cwd
sem -P EXIT=1

$ .venv/bin/python -P -c "print('ok')"
ok
com -P EXIT=0
```

`-P` remove o cwd de `sys.path`; o bootstrap do cwd deixa de sombrear o do install.

## Decisões

- Alvo de CI lista os 7 arquivos de teste tocados/verificados verdes, não só os 4 do comando
  principal, porque os 3 restantes também foram alterados e precisam rodar no gate.
- `result.md` (fora do repo) registra o mesmo aceite e o `HEAD` final.
