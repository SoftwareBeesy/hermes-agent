# SCP112CI — recibo

## O que mudou

`.github/beesy-ci-targets/scp112.txt` ganhou as três linhas de teste que o PR #213 trouxe e que
nunca rodaram no `beesy-ci`: `test_local_foreground_scope.py`, `test_process_registry.py` e
`test_process_registry_escalation.py`. O cabeçalho de comentário e as duas linhas que já existiam
(`test_fleet_guard_path.py`, `test_command_scope.py`) foram mantidos. `_process_registry_signals.py`
ficou de fora de propósito: é auxiliar, não tem teste, e um arquivo sem teste devolve `no tests ran`
(exit 5), deixando o CI vermelho. Nenhum outro `.txt` de `.github/beesy-ci-targets/` foi tocado.

Isso fecha a ressalva do parecer do PR #213
(https://github.com/SoftwareBeesy/hermes-agent/pull/213#issuecomment-8304561339): o recibo
`SCP112.md` registrava que só os dois arquivos originais estavam na lista de CI, e os três demais
não eram exercitados.

## Prova

### 1. `git diff` — só a adição das três linhas

```
diff --git a/.github/beesy-ci-targets/scp112.txt b/.github/beesy-ci-targets/scp112.txt
index 259e706a..8e269c3d 100644
--- a/.github/beesy-ci-targets/scp112.txt
+++ b/.github/beesy-ci-targets/scp112.txt
@@ -2,4 +2,7 @@
 # Um caminho de arquivo de teste por linha; '#' comenta.
 # Cada frente cria o SEU proprio arquivo neste diretorio — nunca edite os outros.
 tests/tools/test_fleet_guard_path.py
-tests/tools/test_command_scope.py
\ No newline at end of file
+tests/tools/test_command_scope.py
+tests/tools/test_local_foreground_scope.py
+tests/tools/test_process_registry.py
+tests/tools/test_process_registry_escalation.py
\ No newline at end of file
```

### 2. Resolução de alvos com o laço do workflow

```
$ for list in .github/beesy-ci-targets/*.txt; do
    while IFS= read -r line || [ -n "$line" ]; do
      line="${line%%#*}"; line="$(printf '%s' "$line" | tr -d '[:space:]')"
      [ -z "$line" ] && continue
      [ -e "$line" ] && printf 'ok %s\n' "$line" || printf 'AUSENTE %s\n' "$line"
    done < "$list"
  done
ok tests/hermes_cli/test_kanban_memory_guard.py
ok tests/ops/test_gateway_restart.py
ok tests/ops/test_oompolicy_continue.py
ok tests/ops/test_troca_origem.py
ok tests/hermes_cli/test_kanban_death_cause.py
ok tests/hermes_cli/test_kanban_drain.py
ok tests/tools/test_kanban_descendant_scope.py
ok tests/plugins/test_kanban_ongoing_bot.py
ok tests/ops/test_painel_deploy.py
ok tests/tools/test_fleet_guard_path.py
ok tests/tools/test_command_scope.py
ok tests/tools/test_local_foreground_scope.py
ok tests/tools/test_process_registry.py
ok tests/tools/test_process_registry_escalation.py
```

Nenhum `AUSENTE`.

### 3. pytest dos cinco alvos do SCP112

```
$ uv sync --frozen --group dev
$ .venv/bin/python -m pytest -q tests/tools/test_fleet_guard_path.py tests/tools/test_command_scope.py \
    tests/tools/test_local_foreground_scope.py tests/tools/test_process_registry.py \
    tests/tools/test_process_registry_escalation.py
142 passed, 4 skipped, 1 warning in 57.61s
```

A contagem (142 passed, 4 skipped) bate com o recibo `SCP112.md`, confirmando que os cinco arquivos
do PR passam juntos.
