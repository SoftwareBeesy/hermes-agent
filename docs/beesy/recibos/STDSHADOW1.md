# STDSHADOW1 — recibo

## Diagnóstico

O worker do kanban nasce com `cwd=<workspace do card>` e `python -m hermes_cli.kanban_worker_client`.
Sem `-P`, o CPython põe o cwd em `sys.path[0]`. Um run anterior deixou no workspace um script com
nome de módulo da stdlib — o caso real foi `inspect.py` — e o primeiro import do runtime pegou o
script do card, matando o worker **antes de qualquer ferramenta** (runs 1284/1285, card
`t_3829d4ff`, 14/12 17:20 e 17:22):

```
File "<frozen runpy>", ...
  kanban_worker_client.py:5 in <module>
    import hermes_bootstrap
  ...
  hermes_cli/runtime_state.py:10 import logging
  logging/__init__.py:26 → traceback.py:13 (import _colorize)
  _colorize.py:157 @dataclass
  dataclasses.py:1222 str(inspect.signature(
AttributeError: module 'inspect' has no attribute 'signature'
  (consider renaming '.../workspaces/t_3829d4ff/inspect.py' since it has the same
   name as the standard library module named 'inspect')
```

Custo: 2 runs de agente perdidos; o card foi para `blocked` por "Agent crash x2".

## Por que `-P` não bastava

`hermes_cli/kanban_db_dispatch.py::_worker_argv` já devolve
`[sys.executable, "-P", "-m", "hermes_cli.kanban_worker_client"]` (WKSAFEPATH, #71/#72). Mas `-P`
é uma barreira **do processo que lança**. O gateway que estava vivo naquela casa (PID 2345) era
anterior ao `-P` e continuou lançando worker sem ele — exatamente a causa dos dois runs. Barreira
que só existe no lançador não protege card nenhum enquanto o lançador for velho.

## As duas barreiras

1. **Prune no próprio cliente** (`kanban_worker_client.py::_drop_cwd_from_sys_path`, chamado antes
   de `import hermes_bootstrap`): remove de `sys.path` as entradas `""`, `"."` e qualquer entrada
   cujo `os.path.realpath` seja igual ao `realpath(os.getcwd())`. É lido do disco a cada spawn, então
   **vale já no próximo worker, sem reiniciar o gateway**. Nunca levanta: cwd apagado, `realpath`
   inválido e qualquer falha são engolidos (a guarda é best-effort, não portão).
2. **`-P` no dispatcher** (`_worker_argv`): continua igual, como segunda barreira para quem já roda o
   gateway novo. Nada do `cwd=` do `Popen` foi tocado — as file tools dependem do cwd real.

## Guarda de admissão

`kanban_worker_preflight.py` ganhou:

- `shadowed_stdlib_modules(workspace)`: nomes ordenados que colidem com top-level da stdlib no raiz
  do workspace (não recursivo), via `<nome>.py|.pyc|.so|.pyd` ou `<nome>/__init__.py`. Inclui nomes
  com underscore (`_colorize`); exclui só dunders. Workspace inexistente/ilegível → `[]`.
- `warn_shadowed_workspace(task, workspace, board)`: escreve **um** comentário no card (autor
  `dispatcher`), com marcador estável `<!-- shadow-stdlib: <sha1> -->` na primeira linha, os arquivos
  relativos, a causa e o remédio (renomear, ex. `inspect.py` → `inspect_relatorio.py`). Idempotente
  pelo marcador; erro de banco/log é logado e não propaga; **nunca recusa o spawn**. Chamado em
  `_default_spawn` logo depois de `refuse_unresolved_model(...)`.

A guarda roda **dentro do dispatcher**: só passa a valer depois de reiniciar o gateway. O prune do
cliente, por outro lado, vale no próximo spawn mesmo com o gateway velho.

## Teste e prova de vermelho

`tests/hermes_cli/test_kanban_worker_stdlib_shadow.py` cobre: unidade do prune em subprocesso, o caso
do card (`inspect.py` que levanta, spawn **sem `-P`**), unidade do scanner e idempotência do aviso.
Alvo de CI: `.github/beesy-ci-targets/kanban-stdlib-shadow.txt`.

### Verde (conserto)

```
$ uv run --frozen --group dev python -m pytest -q \
    tests/hermes_cli/test_kanban_worker_stdlib_shadow.py \
    tests/hermes_cli/test_kanban_worker_safepath.py \
    tests/hermes_cli/test_kanban_worker_spawn_toolsets.py
...........                                                              [100%]
11 passed in 5.94s
```

### Vermelho no base (mudanças de código revertidas, teste mantido)

```
F                                                                        [100%]
...
        combined = proc.stdout + proc.stderr
        assert proc.returncode == 1, combined
>       assert "Kanban owner refused" in combined
E       assert 'Kanban owner refused' in 'Traceback (most recent call last):\n  File "<frozen runpy>", line 203, in _run_module_as_main\n  File "<frozen runpy>...<module>\n    raise RuntimeError(\'shadow inspect importado do cwd\')\nRuntimeError: shadow inspect importado do cwd\n'

tests/hermes_cli/test_kanban_worker_stdlib_shadow.py:67: AssertionError
FAILED tests/hermes_cli/test_kanban_worker_stdlib_shadow.py::test_worker_survives_stdlib_shadow_in_cwd
1 failed in 1.06s
```

### Caso do card com o conserto

```
$ (cd <workspace com inspect.py que levanta> && python -m hermes_cli.kanban_worker_client)
Kanban owner refused: 'HERMES_KANBAN_BOARD'

[kanban-worker-exit] rc=1
RC=1
```

Sem `shadow inspect` e sem `source-update completion failed`.

## Commits

Conserto, teste, alvo de CI e este recibo em um commit (KSHADOW1).
