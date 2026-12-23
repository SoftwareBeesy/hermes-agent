# PAINELBEE2PUB — branch materializada

Materialização da árvore do patch PAINELBEE2 (Hermes v1.0.0 + marca bee.bot) sobre o `main` do
fork, preservando `.github/` do `main` para o push passar (workflows intactos).

## Identidades

| item | hash |
|---|---|
| `P2` (commit final do run PAINELBEE2) | `473a50796f3c96e4d8c20d95352451216ecb7bc8` |
| `MAIN` (base do fork, `c06b9a79`) | `c06b9a7901285e5ee7aceb302bd0d340ab3fcd7f` |
| `P2^{tree}` (árvore final do patch) | `a3b7b1f0b69d7e49d75523f6bdae83acd8d44908` |
| commit-base do run (`P2^^`, `f28252b8` "base: árvore exata do Hermes v1.0.0") | `f28252b8720c82e511bd22f3723632ba6c8c62f0` |
| `P2^^^{tree}` (árvore do v1.0.0, **deve ser** `92b4218d…`) | `92b4218df357eb66aac9c2b5184ef212bf77b39c` ✅ |
| tree do HEAD materializado (antes do arquivo de relatório) | `9c7767ecea76272f12767259018e76b92c3067b9` |

O `92b4218df357eb66aac9c2b5184ef212bf77b39c` bate exatamente com o exigido: a base do patch é a
árvore do Hermes v1.0.0. O commit-base direto (`P2^` = `2f609459`) é o commit de rebrand; a árvore
v1.0.0 limpa está em `P2^^` (`f28252b8`).

## Materialização

`git read-tree -u --reset "$P2"` deixa worktree+index na árvore final do patch. Para devolver o
`.github/` do `main`, o recipe do brief (`git checkout "$MAIN" -- .github`) **não apaga** os
arquivos que só existem no `.github` do v1.0.0 (ex.: `.github/codeql/**`), deixando 33 arquivos a
mais. Usei então:

```bash
git read-tree -u --reset "$P2"
git rm -r -q --cached .github
rm -rf .github
git checkout "$MAIN" -- .github
git add -A
git commit -m "painel dos devs: arvore do Hermes v1.0.0 + marca bee.bot (patch PAINELBEE2)"
```

Resultado: `.github/` idêntico ao `MAIN`; todo o resto idêntico ao `P2` (nenhum arquivo do patch
alterado). `git diff --stat $MAIN..HEAD | tail -1`:

```
 6355 files changed, 446929 insertions(+), 144049 deletions(-)
```

## Provas

```
== 1) git diff --name-only MAIN..HEAD -- .github | wc -l   (tem que ser 0) ==
0

== 2) git diff --name-status P2 HEAD -- .github   (só arquivos de .github) ==
M	.github/CODEOWNERS
M	.github/actions/detect-changes/action.yml
M	.github/actions/setup-pm/README.md
M	.github/actions/setup-pm/action.yml
M	.github/actions/setup-pm/prune/action.yml
M	.github/actions/setup-pm/prune/index.mjs
A	.github/beesy-ci-targets/hermes-runbooks.txt
A	.github/beesy-ci-targets/kanban-settle-knob.txt
A	.github/beesy-ci-targets/kanban-settle.txt
A	.github/beesy-ci-targets/proj-wall.txt
D	.github/codeql/README.md
D	.github/codeql/canaries/README.md
D	.github/codeql/canaries/actions/codeql-canary-untrusted-checkout.yml
D	.github/codeql/canaries/javascript-typescript/web.js
D	.github/codeql/canaries/python/extended.py
D	.github/codeql/canaries/python/hashing.py
D	.github/codeql/canaries/python/output.py
D	.github/codeql/canaries/python/routes.py
D	.github/codeql/canaries/python/storage.py
D	.github/codeql/canaries/rust/Cargo.toml
D	.github/codeql/canaries/rust/src/lib.rs
D	.github/codeql/extensions/hermes-path-validators/codeql-pack.yml
D	.github/codeql/extensions/hermes-path-validators/models/path-validators.model.yml
D	.github/codeql/queries/hermes-python/CredentialInOutput.md
D	.github/codeql/queries/hermes-python/CredentialInOutput.ql
D	.github/codeql/queries/hermes-python/CredentialInStorage.md
D	.github/codeql/queries/hermes-python/CredentialInStorage.ql
D	.github/codeql/queries/hermes-python/HermesCredentials.qll
D	.github/codeql/queries/hermes-python/PathInjectionHermes.md
D	.github/codeql/queries/hermes-python/PathInjectionHermes.ql
D	.github/codeql/queries/hermes-python/WeakFilePermissionsHermes.md
D	.github/codeql/queries/hermes-python/WeakFilePermissionsHermes.ql
D	.github/codeql/queries/hermes-python/WeakSensitiveDataHashingHermes.md
D	.github/codeql/queries/hermes-python/WeakSensitiveDataHashingHermes.ql
D	.github/codeql/queries/hermes-python/qlpack.yml
D	.github/codeql/suites/actions-extra.qls
D	.github/codeql/suites/javascript-extra.qls
D	.github/codeql/suites/python-extra.qls
D	.github/codeql/trusted-functions.json
M	.github/scripts/run-workspace-checks.mjs
M	.github/workflows/README.md
A	.github/workflows/beesy-ci.yml
A	.github/workflows/beesy-desktop-ci.yml
M	.github/workflows/ci.yaml
D	.github/workflows/codeql-canaries.yml
D	.github/workflows/codeql.yml
M	.github/workflows/desktop-bundled-release.yml
M	.github/workflows/docs-site-checks.yml
M	.github/workflows/e2e-desktop-core.yml
A	.github/workflows/e2e-desktop.yml
M	.github/workflows/js-autofix.yml
M	.github/workflows/js-tests.yml
M	.github/workflows/lint.yml
D	.github/workflows/plugin-catalog-review-relay.yml
D	.github/workflows/plugin-catalog-trusted-tier.yml
M	.github/workflows/repo-guards.yml
M	.github/workflows/tests-os.yml
M	.github/workflows/tests.yml

== 3) git diff --name-only P2 HEAD | grep -v '^\.github/' | wc -l   (tem que ser 0) ==
0

== 4) git ls-tree -r HEAD --name-only | wc -l ==
30351

== 5) git show HEAD:apps/shared/src/portal-shell-flag.ts | grep -n PORTAL_SHELL_RELEASE_ENABLED ==
11:export const PORTAL_SHELL_RELEASE_ENABLED: boolean = false

== 6) git show HEAD:apps/desktop/index.html | grep -o "<title>[^<]*</title>" ==
<title>bee.bot</title>

== 7) git show HEAD:apps/desktop/src/lib/browser-transport.ts | grep -c X-Hermes-Session-Token   (>=1) ==
1

== 8) git show HEAD:apps/desktop/src/i18n/en.ts | grep -cE "Hermes|Nous"   (nota) ==
12

== 9) git log --oneline -2 ==
901f4995 painel dos devs: arvore do Hermes v1.0.0 + marca bee.bot (patch PAINELBEE2)
c06b9a79 CONFIRMGD1: guard the confirm-dialog close timer with closeAfter (#83)
```

## Notas

- O patch PAINELBEE2 toca 15 arquivos; **nenhum** em `.github/` (verificado:
  `git diff --name-only P2^^ P2 -- .github | wc -l` = 0). O motivo da recusa original era a árvore
  v1.0.0 diferir do `main` do fork em `.github/workflows`.
- Proibições respeitadas: sem push/merge/rebase/`gh pr create`, sem troca de branch, sem `--force`,
  sem editar o conteúdo do patch, sem tocar em `browser-transport.ts`/`client.ts`, sem copiar
  `node_modules` (só `git read-tree` de arquivos versionados).
