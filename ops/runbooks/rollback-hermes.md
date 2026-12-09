# rollback — Hermes Agent na frota (hermes-agent)

Runbook de rollback do repositório `SoftwareBeesy/hermes-agent` (fork do upstream
`NousResearch/hermes-agent`). Existe porque o merge na `main` **pode virar deploy** de duas formas:
o site/docs vão para o GitHub Pages por `.github/workflows/deploy-site.yml` (push na `main` em
`website/**`, `skills/**`, `optional-skills/**`, `plugin-catalog/**`) e a frota puxa a `main` do fork
pelo updater (`hermes update --yes --branch main`). O porteiro de merge exige `ops/runbooks/rollback*`
neste repo exatamente por isso.

Três passos, sempre nesta ordem: **reverter → redeployar → verificar**.

## Quando usar

- agente da frota quebrado (gateway não sobe, CLI erra, `hermes pm` inconsistente) depois de um merge.
- site/docs publicado errado depois de um push em `website/**` ou `plugin-catalog/**`.
- decisão do operador de desfazer um commit que já está na `main` do fork.

## O que o merge dispara (medido em 09/12/2026, `main` = `a9be06ec2d4d`)

| o que mudou | o que sobe sozinho | como |
|---|---|---|
| `website/**`, `skills/**`, `optional-skills/**`, `plugin-catalog/**` | site/docs no GitHub Pages | `deploy-site.yml` (`push` na `main` e `release: published`) |
| qualquer caminho | CI (`ci.yaml` → `all-checks-pass`), `docker.yml` build/test | `push` na `main` |
| imagem Docker publicada | **não** — o publish é gated em `github.repository == 'NousResearch/hermes-agent'` | `docker.yml` |
| host da frota | **nada automático** | updater: `hermes update --yes --branch main` |

Consequência prática: no fork, merge na `main` **não** troca o Hermes de nenhum host. Quem troca é o
updater, host por host. Por isso o rollback tem duas partes: reverter o código e **reapontar a frota**.

## Passo 1 — Reverter

```bash
git fetch origin
git log --oneline -5 origin/main          # identifique o commit que entrou
git revert --no-edit <sha>                # squash commit: 1 pai
git revert --no-edit -m 1 <merge-sha>     # se for merge commit (2 pais)
```

- Entrega do revert: PR `fix/revert-<sha8>` → `main`, mergeado com `--match-head-commit` (o bot não
  empurra na `main`; lei R30 da frota). Nunca `reset` na `main`.
- O revert conserta o código; **não** devolve sozinho o binário/checkout de nenhum host — isso é o
  passo 2.

## Passo 2 — Redeployar

O deploy da frota é o updater apontando para o fork, com pausa antes de qualquer mutação de git (é o
mesmo desenho do `ops/runbooks/troca-origem.sh`).

### 2a. Site/docs (Pages)

O merge do revert já republica se ele tocar `website/**`, `skills/**`, `optional-skills/**` ou
`plugin-catalog/**`. Se não tocar:

```bash
gh workflow run deploy-site.yml --ref main
gh run list --workflow deploy-site.yml -L1
```

### 2b. Host da frota — voltar o checkout para o commit anterior

Por host, com o install dir e o HERMES_HOME do host (defaults do repo:
`/home/beesy/.hermes/hermes-agent` e `/home/beesy/.hermes`):

```bash
hermes pause                                  # cria o ESTOP: a frota para antes da mutação
git -C /home/beesy/.hermes/hermes-agent fetch --force --tags origin
git -C /home/beesy/.hermes/hermes-agent checkout --force --detach <sha-anterior-ou-tag>
hermes pm repair
```

- `<sha-anterior-ou-tag>` é o commit/tag que estava no ar **antes** do merge (ou o pin do revert já
  mergeado). Confira o alvo antes: `git -C … rev-parse <ref>` e compare com o `HEAD` atual.
- `checkout --force` **descarta modificação de arquivo versionado** no clone; arquivo não
  versionado sobrevive e ainda pode reprovar o gate. Se houver arquivo não versionado suspeito,
  mova-o para fora do clone antes do checkout.
- Se o update em si é o caminho desejado (revert já na `main`), a alternativa é
  `hermes update --yes --branch main` — mesmo efeito, pega o `HEAD` da `main` do fork.

### 2c. Retomar a frota

```bash
hermes resume                                 # ou: bash ops/runbooks/troca-origem.sh --resume
bash ops/runbooks/troca-origem.sh --smoke     # valida o resultado (exit 0 = ok, 2 = abort, 3 = falha)
```

`--smoke` é o validador que já existe no repo: ele confere versão, `git log`, worktree limpo e o pin.
Não invente smoke próprio quando ele responde.

## Passo 3 — Verificar

```bash
git -C /home/beesy/.hermes/hermes-agent describe --tags HEAD
git -C /home/beesy/.hermes/hermes-agent rev-parse HEAD        # esperado: <sha-anterior>
git -C /home/beesy/.hermes/hermes-agent status --porcelain    # esperado: vazio
hermes --version                                              # esperado: contém a versão/tag alvo
systemctl --user is-active hermes-gateway                     # esperado: active
```

Fecha o incidente quando: `HEAD` é o sha alvo, o worktree está limpo, `hermes --version` mostra a
versão alvo e a unit do gateway está `active`. Sem essas quatro provas, é "não medido".

## Se o passo 3 falhar

- `hermes pm repair` falhou: não repita `checkout` às cegas — abra card
  `[runbook] hermes-agent: pm repair após rollback` com a saída literal e mantenha a frota pausada.
- Unit não sobe: `systemctl --user status hermes-gateway` + `journalctl --user -u hermes-gateway -n 50`
  no registro; o rollback do código já está feito e não deve ser desfeito.
- Divergência de tag/commit (o pin não bate com o `HEAD` do ref): **pare** — é o mesmo critério do
  `troca-origem-rollback.sh`, que aborta com `exit 2` sem tocar em `HEAD` nem no worktree.

## Registro (o que fica no card do incidente)

Host, sha de origem e de destino, saída de `--smoke`, `hermes --version`, `git status --porcelain` e
`systemctl --user is-active hermes-gateway`.
