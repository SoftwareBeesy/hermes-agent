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
| P-06 | `fix(kanban)`: a seção de proveniência do recibo de aceitação entra na rede best-effort (`gh_identity: "unknown"` quando o escopo do perfil não pode ser lido) e as duas tuplas de exceção ganham `RuntimeError`/`ImportError` — o fecho do card nunca estoura por causa do rótulo | `hermes_cli/kanban_pr_acceptance.py`, `hermes_cli/kanban_pr_acceptance_store.py`, `tests/hermes_cli/test_kanban_pr_acceptance_provenance.py`, `.github/beesy-ci-targets/kanban-pr-provenance.txt` | empilhado sobre P-05/#39 — o sha do squash-merge em `release/v0.23.5.1` é a referência definitiva | `release/v0.23.5.1` (`df9824e3`) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_pr_acceptance_provenance.py tests/hermes_cli/test_kanban_pr_acceptance.py tests/hermes_cli/test_kanban_pr_acceptance_identity.py` |

## Já embutidos na staging `front/v0.23.5` (antes da série)

| commit | o que é | como verificar |
|---|---|---|
| `b60081896a` | `beesy-ci` mínimo (`ubuntu-latest`, `uv sync --frozen --group dev`) e os alvos em `.github/beesy-ci-targets/*.txt` | check `beesy-ci` verde no head |
| `9a4a514a` | porte do gate de admissão por RAM livre (RAMADMIT, PR #8) | `.venv/bin/python -m pytest -q tests/hermes_cli/test_kanban_memory_guard.py tests/gateway/test_kanban_dispatcher_live_caps.py` |
