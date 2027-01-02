# OWN112DOC — fecha A1, A2 e A3 do parecer do PR 225

Limpeza de texto pedida pelo parecer da revisão independente (`fb-glm`) do PR 225
(`https://github.com/SoftwareBeesy/hermes-agent/pull/225#issuecomment-8306349587`). Nenhum código de
produto foi tocado: só o recibo `OWN112.md`, o fim de `.github/beesy-ci-targets/own112-adopt.txt` e
este recibo.

## Base / referência

- Base do run: `front/v1.1.2` @ `c4ccc77a19b000c5f54ef5eb7db27ef860589066` (PR 225 já mergeado).
- Branch do run: `front/OWN112DOC-dev-c4ccc772365`.
- Parecer: PR 225, issuecomment `8306349587`.

## Achados e o que mudou

### A1 — linha deslocada no recibo

O parecer dizia que `OWN112.md` citava `infrastructure: bool` em `kanban_db_dispatch.py:1343`; a
assinatura real está em `:1350` (`_account_crashes` em `:1210` estava correto). Conferido na árvore:

- `grep -n "infrastructure: bool" hermes_cli/kanban_db_dispatch.py` → `1350:    infrastructure: bool = False,`.
- `sed -n '1345,1355p' hermes_cli/kanban_db_dispatch.py` mostra a assinatura em `:1350`.

Mudança: `hermes_cli/kanban_db_dispatch.py:1343` → `hermes_cli/kanban_db_dispatch.py:1350`, sem
tocar no resto do parágrafo.

### A2 — resumo de teste impreciso

O item 4 de `OWN112.md` dizia `45 passed` **e** admitia resíduo pré-existente no mesmo comando, o que
não fecha (com uma falha, o resumo não é "45 passed, EXIT=0"). O resíduo é
`tests/hermes_cli/test_gateway_runtime_discovery.py::test_an_open_control_directory_names_its_path_and_mode`,
que falha igual na árvore pura da base — não é regressão do PR.

Mudança: `→ \`45 passed\` (só o resíduo pré-existente abaixo), EXIT=0.` passa a
`→ \`1 failed (resíduo pré-existente, reproduzido na árvore pura da base) + 45 passed\`, EXIT=1. A falha não é regressão do PR.`
Nenhuma outra contagem de teste foi alterada.

### A3 — EOL final

`.github/beesy-ci-targets/own112-adopt.txt` era o único `.txt` de alvos sem newline no fim; o parser
do CI tolera (`while IFS= read -r line || [ -n "$line" ]`), mas é higiene. Mudança: só o `\n` final;
nenhuma linha de alvo foi tocada.

## Provas (comando + saída)

1. `git diff` completo — só os três pontos:

```diff
diff --git a/.github/beesy-ci-targets/own112-adopt.txt b/.github/beesy-ci-targets/own112-adopt.txt
index f2a847b8..413af7a5 100644
--- a/.github/beesy-ci-targets/own112-adopt.txt
+++ b/.github/beesy-ci-targets/own112-adopt.txt
@@ -6,4 +6,4 @@ tests/hermes_cli/test_gateway_runtime_multiplexer_slow.py
 tests/agent/test_worker_rpc_patience.py
 tests/agent/test_worker_receipt_recovery.py
 tests/agent/test_worker_rpc_connection_reuse.py
-tests/agent/test_detached_worker_connect_retry.py
\ No newline at end of file
+tests/agent/test_detached_worker_connect_retry.py
diff --git a/docs/beesy/recibos/OWN112.md b/docs/beesy/recibos/OWN112.md
index 068cfe79..e1ff79b6 100644
--- a/docs/beesy/recibos/OWN112.md
+++ b/docs/beesy/recibos/OWN112.md
@@ -39,7 +39,7 @@ não tem. Decisão por item: **portar/adaptar** (worker.adopt) ou **largar/regis
 
 - Grep na BASE: `owner_absent_infrastructure`, `owner_stalled_infrastructure`, `infra_failures`,
   `INFRA_FAILURE_LIMIT` **não existem**. Só há o booleano `infrastructure=` em
-  `hermes_cli/kanban_db_dispatch.py:1343`; `_account_crashes` (`:1210`) não chama os
+  `hermes_cli/kanban_db_dispatch.py:1350`; `_account_crashes` (`:1210`) não chama os
   `owner_*_infrastructure`. Portar D2 sem o lote `7fb42a0e5` seria inventar schema/caminho; fica
   registrado como dependência.
 
@@ -97,7 +97,8 @@ Env: `.venv` via `uv sync --frozen --group dev`, Python 3.14.10, `ruff 0.15.22`.
 4. Regressão D1/D2 e sessão:
    `test_runtime_session_store.py test_worker_rpc_patience.py test_worker_receipt_recovery.py
    test_worker_rpc_connection_reuse.py tests/hermes_cli/test_gateway_runtime_discovery.py`
-   → `45 passed` (só o resíduo pré-existente abaixo), EXIT=0.
+   → `1 failed (resíduo pré-existente, reproduzido na árvore pura da base) + 45 passed`,
+   EXIT=1. A falha não é regressão do PR.
 5. `execute`/controles:
    `tests/gateway/test_managed_worker_route_key.py test_managed_worker_schedule_outcome.py`
    → `19 passed`; `tests/agent/test_detached_worker_controls.py
```

2. `grep -n "1350\|1343" docs/beesy/recibos/OWN112.md` — não sobrou `:1343` referindo a assinatura:

```
42:  `hermes_cli/kanban_db_dispatch.py:1350`; `_account_crashes` (`:1210`) não chama os
```

3. `tail -c 1 .github/beesy-ci-targets/own112-adopt.txt | od -c` — EOL final presente:

```
0000000  \n
0000001
```

4. `git log -1 --format=%H` (HEAD da base, provas no working tree antes do commit) e
   `sha256sum docs/beesy/recibos/OWN112.md` (recibo depois do conserto):

```
c4ccc77a19b000c5f54ef5eb7db27ef860589066
d9672bf5cb81a46c6224bfb17b0cba62a615391a6c31a073c497d59dda096bea  docs/beesy/recibos/OWN112.md
```

Commit único do run: `docs(own112): fecha A1, A2 e A3 do parecer do PR 225 (OWN112DOC)`.
