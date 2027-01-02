# KAN112DOC — recibo

Fecha as três ressalvas do parecer da revisão independente (`fb-glm`) do PR 224. Base
`front/v1.1.2` em `b55687f46933237b9137526b524badd689307182`. Só doc e recibo; nenhum código de
produto nem alvo de CI foi tocado.

## Achados e o que mudou

- **R1 — justificativa falsa e seção não traduzida.** O `KAN112.md` dizia que a 1.1.2 não mantém
  tradução `zh-Hans` da página de kanban. Falso: `apps/docs/content/zh-Hans/user-guide/features/kanban.md`
  existe (875 linhas antes). Reescrevi a justificativa para a verdade (a tradução existe; faltava
  traduzir a seção nova) e traduzi a seção **Work state** para o `zh-Hans`, na mesma posição do
  arquivo em inglês (logo antes de `## 仪表盘（GUI）`), copiando os termos que o próprio arquivo já
  usa (`看板`, `卡片`, `worker`, `正文`, `评论`, `附件`, `先前尝试`) e mantendo os blocos de código
  (os sete campos em português e o literal `## Work state`) sem tradução.
- **R2 — descarte não declarado (MGRSEAT).** Acrescentei ao `KAN112.md`, na parte de MGRSEAT, que
  `validate_assignee` (`hermes_cli/kanban_assignee.py`, do TPRFLOOR1/PR #204) foi **largado**: é
  unidade de outro lote e não existe na 1.1.2. Consequência: `kanban_assign` na 1.1.2 aceita
  assignee sem validar que o perfil existe, igual ao que o `create` da 1.1.2 já faz.
- **R3 — contagem da prova de mutação do FENCE.** Troquei "2 failed, 1 passed" pela contagem com o
  contexto da rodada: com `-x`, **2 failed** e o resto não roda; no arquivo inteiro sem `-x`,
  **2–3 failed** (o guard `test_child_shell_can_write_a_kanban_board_outside_its_lineage_root` é
  instável na árvore pura e passa 2× na árvore do PR). A prova vermelha continua de pé.

## Provas

### 1. `git diff --stat` e diff completo

```text
 apps/docs/content/zh-Hans/user-guide/features/kanban.md |  4 ++++
 docs/beesy/recibos/KAN112.md                            | 10 +++++++---
 2 files changed, 11 insertions(+), 3 deletions(-)
```

```diff
diff --git a/apps/docs/content/zh-Hans/user-guide/features/kanban.md b/apps/docs/content/zh-Hans/user-guide/features/kanban.md
index b0e604ce..7ec74dfa 100644
--- a/apps/docs/content/zh-Hans/user-guide/features/kanban.md
+++ b/apps/docs/content/zh-Hans/user-guide/features/kanban.md
@@ -393,6 +393,10 @@ kanban_complete(
 
 为获得最佳效果，将其与工具集限制为看板操作（`kanban`、`gateway`、`memory`）的智能体配对，这样编排器即使尝试也无法执行实现任务。
 
+## 工作状态
+
+卡片在 `## Estado de trabalho` 块中携带自己的工作状态，包含七个字段：`objetivo`、`aceite`、`feito`、`próximo passo`、`decisões aplicáveis`、`evidências` 和 `bloqueio`。最新的快照胜出：卡片正文是开篇内容，任何后续以该标题**开头**的评论都是 worker 写入的更新快照。worker 上下文会在头部之后、正文、附件、先前尝试和评论线程之前立即渲染胜出的快照，因此没有历史记录的 worker 可以从卡片恢复；快照评论不会作为普通线程评论重复出现。使用英文标签的 `## Work state` 解析方式相同。
+
 ## 仪表盘（GUI）
 
 `/kanban` CLI 和斜杠命令足以无头运行看板，但可视化看板通常是人工介入的正确界面：分诊、跨智能体监督、阅读评论线程以及在列之间拖动卡片。Hermes 将此作为**内置仪表盘插件**在 `plugins/kanban/` 中提供 —— 不是核心功能，不是单独的服务 —— 遵循[扩展仪表盘](./extending-the-dashboard)中描述的模型。
diff --git a/docs/beesy/recibos/KAN112.md b/docs/beesy/recibos/KAN112.md
index ef303215..0455779e 100644
--- a/docs/beesy/recibos/KAN112.md
+++ b/docs/beesy/recibos/KAN112.md
@@ -47,6 +47,9 @@ para um worker sem histórico retomar do card.
   board e origem.
 - `kanban_assign` entra em `_HERMES_CORE_TOOLS` e em `EXPOSED_TOOLS` do MCP; o schema novo está em
   `kanban_tools_schemas.py`.
+- `validate_assignee` (`hermes_cli/kanban_assignee.py`, do TPRFLOOR1/PR #204) foi **largado**: é
+  unidade de outro lote e não existe na 1.1.2. Consequência: `kanban_assign` na 1.1.2 aceita
+  assignee sem validar que o perfil existe, igual ao que o `create` da 1.1.2 já faz.
 - Alvos CI: `.github/beesy-ci-targets/kanban-manager-seat.txt`,
   `.github/beesy-ci-targets/kanban-workstate.txt`.
 
@@ -88,7 +91,7 @@ Runner canônico, test env do checkout (`pm.testenv`, Python 3.14.9):
 
 | Unidade | Reversão | Resultado |
 |---|---|---|
-| FENCE | `git checkout 7bb5d2011a -- agent/delegation_context.py` | **2 failed, 1 passed**: `worker_shell_settles_a_foreign_card...` e `..._another_board` falham no CLI base; `delegate_child_shell_stays_fenced` verde é o guard que não deve mudar |
+| FENCE | `git checkout 7bb5d2011a -- agent/delegation_context.py` | com `-x`, **2 failed** (`worker_shell_settles_a_foreign_card...` e `..._another_board` falham no CLI base) e o resto não roda; no arquivo inteiro sem `-x`, **2–3 failed** — o guard `test_child_shell_can_write_a_kanban_board_outside_its_lineage_root` é instável na árvore pura e passa 2× na árvore do PR; `delegate_child_shell_stays_fenced` segue verde como guard que não deve mudar |
 | AUTH102 | `git checkout 7bb5d2011a -- .../auth.md` | **3 failed** (banner, token login, `hosts.yml`) |
 | MGRSEAT | `git checkout 7bb5d2011a -- tools/kanban_tools.py` (schema novo mantido) | primeiro teste falha com `AttributeError: ... has no attribute '_handle_assign'`; `-x` encerra aí |
 | KANSTATE1 | `git checkout 7bb5d2011a -- hermes_cli/kanban_db_context.py` | `test_work_state_precedes_body` falha (body em 107 < estado em 164); os 4 anteriores passam como guards |
@@ -99,8 +102,9 @@ Código restaurado; as suítes de 1–3 voltaram verdes, EXIT=0.
 
 - O runner canônico mata cada arquivo em 300 s por padrão; `test_kanban_tools.py` e
   `test_kanban_db.py` passam de 300 s neste host e foram rodados com `--file-timeout 900`.
-- A doc do work state entrou só em `en`; a árvore 1.1.2 não mantém tradução `zh-Hans` para essa
-  página e a mudança é uma seção nova no fim do guia.
+- A doc do work state entrou primeiro só em `en`; a árvore 1.1.2 já mantém a tradução `zh-Hans`
+  desta página, e a seção nova `## Work state` foi traduzida em KAN112DOC, na mesma posição do
+  arquivo em inglês.
 - Não rodei a suíte inteira; rodei as quatro unidades, o snapshot de prompt, MCP/toolsets e a
   vizinhança kanban listada acima.
```

O recibo novo (`docs/beesy/recibos/KAN112DOC.md`) é arquivo adicionado por este commit.

### 2. `wc -l` e `grep` na seção traduzida

Antes:

```text
$ wc -l apps/docs/content/zh-Hans/user-guide/features/kanban.md
875 apps/docs/content/zh-Hans/user-guide/features/kanban.md
```

Depois:

```text
$ wc -l apps/docs/content/zh-Hans/user-guide/features/kanban.md
879 apps/docs/content/zh-Hans/user-guide/features/kanban.md
```

```text
$ grep -n "状态\|Work state\|工作状态" apps/docs/content/zh-Hans/user-guide/features/kanban.md | head
38:| 形态 | RPC 调用（fork → join） | 持久化消息队列 + 状态机 |
58:- **Task（任务）** —— 包含标题、可选正文、一个受让人（智能体名称）、状态（`triage | todo | ready | running | blocked | review | done | archived`）、可选租户命名空间、可选幂等键（用于重试自动化的去重）的一行记录。
308:最终的 `kanban_complete` / `kanban_block` 调用是 worker 协议的一部分。如果 worker 进程以状态 0 退出而任务仍处于 `running` 状态，调度器将其视为协议违规，发出 `protocol_violation` 事件，并在下一个 tick 自动阻塞任务而不是重新启动它进入同一循环。这通常意味着模型写了一个纯文本答案并退出，而没有使用 Kanban 工具界面。
396:## 工作状态
398:卡片在 `## Estado de trabalho` 块中携带自己的工作状态，包含七个字段：`objetivo`、`aceite`、`feito`、`próximo passo`、`decisões aplicáveis`、`evidências` 和 `bloqueio`。最新的快照胜出：卡片正文是开篇内容，任何后续以该标题**开头**的评论都是 worker 写入的更新快照。worker 上下文会在头部之后、正文、附件、先前尝试和评论线程之前立即渲染胜出的快照，因此没有历史记录的 worker 可以从卡片恢复；快照评论不会作为普通线程评论重复出现。使用英文标签的 `## Work state` 解析方式相同。
413:- 一个 **Kanban** 标签页，每个状态显示一列：`triage`、`todo`、`ready`、`running`、`blocked`、`done`（开启切换时还有 `archived`）。
```

A seção entra na posição certa: entre o parágrafo do orchestrator e `## 仪表盘（GUI）`, como no
arquivo em inglês.

### 3. Inglês intocado

```text
$ git diff b55687f469 -- apps/docs/content/en/user-guide/features/kanban.md
$
```

Saída vazia (nenhuma diferença).

### 4. `uv sync` e `scripts/check`

```text
$ uv sync --frozen --group dev
...
Installed 300+ packages (exit 0)
```

```text
$ .venv/bin/python scripts/check --base b55687f46933237b9137526b524badd689307182
...
scripts/check: 9 checks, ok
scripts/check: 16 skipped, nothing they judge changed (footguns, detached-spawns, install-root, config-writers, config-readers, dotenv-readers, profile-create-entry, tool-discovery, packaged-imports, os-marker-fakes, agents-md, dockerfile-downloads, lazy-deps, desktop-design-tokens, backend-imports, ruff); --full runs every check on the whole tree
```

Checagem de docs do repo (pytest de docs):

```text
$ HERMES_PYTHON=.venv/bin/python scripts/run_tests.sh tests/docs_site/test_content_syntax.py
=== Summary: 1 files, 15 tests passed, 0 failed (100% complete) ===

$ HERMES_PYTHON=.venv/bin/python scripts/run_tests.sh tests/ci/test_docs_drift.py
=== Summary: 1 files, 5 tests passed, 0 failed (100% complete) ===
```

## Resíduo conhecido

- Nenhum alvo de CI nem código de produto foi tocado; só doc (`zh-Hans`) e recibo.
