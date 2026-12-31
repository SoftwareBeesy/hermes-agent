# Runbooks de ops

Scripts operacionais determinísticos, versionados com o código e executados pelo
`runbook-exec` (argv explícito, sem montar comando por string). Cada script tem um
manifesto `<nome>.runbook.yaml` ao lado, com `sha256` do script, `args`, `exit_codes`,
`smoke` e, quando existe, `rollback`.

## troca-origem

Troca a origem do updater do Hermes do upstream (`NousResearch/hermes-agent`) para o
fork da Beesy (`SoftwareBeesy/hermes-agent`, ref de instalação `release/v0.23.5.1`, pin
explícito), pausando a frota antes de qualquer mutação de git. A `release/v0.23.5.1` é a
linha de release, congelada por tag; a `main` é linha de integração e **não** é fonte de
instalação. **Não retoma sozinho**: a retomada é um passo
separado (`--resume`), para que o operador confirme o resultado e rode o smoke.

Fluxo: `--apply` → valida precondições → `hermes pause` (cria `ESTOP`) → `origin` passa
a apontar para o fork → `hermes update --yes --branch release/v0.23.5.1` → prova (`--version`,
`git log`, `git status --porcelain`, `HEAD == --pin`) → grava estado e mantém a frota
pausada. Depois o operador roda `--resume`, que retoma e executa o smoke pós-resume.

```
/bin/bash ops/runbooks/troca-origem.sh --dry-run   # planeja, não muta nada
/bin/bash ops/runbooks/troca-origem.sh --apply --pin <40-hex>
/bin/bash ops/runbooks/troca-origem.sh --resume
```

O `--apply` é idempotente: rodar de novo com o mesmo pin, estado `applied`, `origin` no
fork, `HEAD` no pin e o mesmo `script_sha256` apenas re-pausa e não repete o `update`.

## troca-origem-rollback

Volta o updater ao upstream estável (`v0.23.5` = `a428f5344f777ccafe389c79d5b09384abef1437`)
deterministicamente pela tag, não pelo canal `stable` (que já aponta para `v0.23.6`). Fluxo:
busca a tag no upstream e confere que `refs/tags/<tag>^{commit} == --expect-commit`
(divergência aborta com exit 2 sem tocar em `HEAD`, `origin` nem no worktree, e sem
`pause`/`update`/`pm repair`; o `git fetch --force` da tag, que **precede** o abort, atualiza
a ref local da tag e baixa objetos no clone — é benigno, e é assim que a prova é feita) → pausa (`ESTOP`) → devolve `origin` ao upstream →
`git checkout --force --detach` da tag → `hermes pm repair` → prova (`git describe --tags HEAD`
igual a `--tag`, `--version` contém a tag, `HEAD == --expect-commit`, worktree limpo) →
`hermes update --set-channel stable` **só** para restaurar o registro do canal (nunca puxa
`v0.23.6` e nunca roda `update --yes` no meio) → delega o `--resume`/smoke ao script
principal. Rodar duas vezes é seguro: se `origin` já é o upstream e o `HEAD` já é o commit
esperado, imprime `ROLLBACK JA APLICADO` e sai 0 sem `update`.

O `git checkout --force --detach` **descarta modificações em arquivos rastreados** no
install-dir. Arquivos não rastreados sobrevivem ao checkout e ainda reprovam o gate de
`git status --porcelain` seguinte (fail-closed), então limpe-os antes de rodar o rollback.

```
/bin/bash ops/runbooks/troca-origem-rollback.sh
```

O script principal encaminha `--rollback` para este arquivo (e este aceita
`--rollback` como no-op), então `troca-origem.sh --rollback` é válido.

## painel-deploy

Publica o painel do dashboard no install do Hermes: reconstrói o `web_dist` (ou copia um
`--dist-src` já buildado), instala os temas Bee.Bot em `<hermes-home>/dashboard-themes`,
instala o plugin do dashboard a partir do kit e roda o smoke embutido. **Antes de qualquer
escrita** grava um backup verificado em `<hermes-home>/backups/painel/<ts>/`:
`web_dist.tar.gz`, `dashboard-themes.tar.gz`, `plugins.tar.gz`, `SHA256SUMS` e `META.json`
(com `expect_head` e o sha do `index.html` de então). Cada tar é conferido com
`tar -tzf` e o `SHA256SUMS` com `sha256sum -c`; só depois o ponteiro `ULTIMO` é escrito —
um backup incompleto nunca vira o backup do rollback.

Componentes ausentes na hora do backup (instalação nova) não geram tar: gravam um marcador
`AUSENTE-<componente>.txt` e o rollback sabe que deve **remover** em vez de restaurar.
O `--apply` exige `--expect-head` (40-hex do `HEAD` esperado) e aborta com exit 2 se o
`HEAD` real divergir, imprimindo os dois shas. Sem plugins no kit, exige `--sem-plugins`.

Idempotência: tema com o mesmo sha e plugin com a mesma assinatura de diretório viram
`igual`/`iguais` e não são reescritos. O `web_dist` é sempre rebuilt (ou recopiado), então
rodar de novo é seguro. O smoke embutido confirma tema ativo, endpoint de plugins, e que o
`index.html` servido bate byte a byte (após normalizar CRLF) com o local, incluindo o asset.

Decisões de contrato: o `--resume` foi **removido** porque o runbook é atômico e idempotente —
retomada não existe; quem reaplicar roda o runbook de novo (e `--resume` agora é argumento
desconhecido, exit 2). No `manifest.json` do plugin, `entry` ausente ou vazio cai em
`dist/index.js`, o default do loader. O diretório do plugin e o `dashboard/` dele têm de
resolver dentro do kit; symlink para fora aborta com `plugin fora do kit` ou
`dashboard fora do plugin` (exit 2).

```
/bin/bash ops/runbooks/painel-deploy.sh --dry-run --expect-head <40-hex> --sem-plugins
/bin/bash ops/runbooks/painel-deploy.sh --apply --expect-head <40-hex>
/bin/bash ops/runbooks/painel-deploy.sh --smoke --port 9120
```

## painel-deploy-rollback

Desfaz o `painel-deploy` restaurando o backup apontado por
`<hermes-home>/backups/painel/ULTIMO`, ou por `--backup-dir`. Sem backup legível (arquivo
ausente, `META.json` faltando ou já com `ROLLED_BACK`) é **no-op**: imprime
`verdict:"nada a desfazer"` e sai 0, então pode rodar quantas vezes for preciso. O atual
`web_dist` e os temas correntes são movidos para `<componente>.rollback-<ts>` antes de
extrair, preservando a evidência. O `index.html` restaurado é conferido contra o sha
gravado em `META.json`; divergência é exit 3. Os plugins instalados no deploy
(`plugins-instalados.txt`) são removidos e o `plugins.tar.gz` é reextraído por cima.
Depois do sucesso grava `ROLLED_BACK` e apaga o `ULTIMO`. O smoke só roda com `--smoke`
(delega ao script principal).

```
/bin/bash ops/runbooks/painel-deploy-rollback.sh --dry-run
/bin/bash ops/runbooks/painel-deploy-rollback.sh
/bin/bash ops/runbooks/painel-deploy-rollback.sh --smoke --port 9120
```

## gateway-restart

Único caminho aprovado para reiniciar o gateway da frota (58 perfis sob a unit de
usuário `hermes-gateway`). Reinicia a unit, espera `active`, prova o `MainPID` novo, lê a
linha `PATH=` de `/proc/<pid>/environ` e roda `fleet_guard_path --check` (tem de sair 0 e
imprimir `^ok: `). Grava estado em `<hermes-home>/.state/gateway-restart.<profile>.json`
(default `prod`) com `mainpid_antes`/`mainpid_depois`, `active_enter`, `path_do_gateway`,
`fleet_guard_check` e `card`; a última linha da stdout é um recibo JSON `{"runbook":
"gateway-restart", "verdict": "ok", ...}`.

Guard de cgroup: se o processo atual roda **dentro** da própria unit alvo
(`.../<unit>.service`), `systemctl --user restart` mataria o runbook e o executor
(`KillMode=mixed` + `ExecStop`/`systemd_stop_mark`/`cgroup_cleanup` + `TimeoutStopSec=70`),
então o script recusa com exit 2 e ensina a rodar de unit transiente
(`systemd-run --user --collect --unit=gw-restart-<ts> /usr/local/bin/runbook-exec ...`). O
cgroup é lido de `GATEWAY_RESTART_SELFCGROUP` quando a variável existe (seam de teste),
senão de `/proc/self/cgroup`.

```
/bin/bash ops/runbooks/gateway-restart.sh --dry-run
/bin/bash ops/runbooks/gateway-restart.sh
/bin/bash ops/runbooks/gateway-restart.sh --smoke
```

Qualquer prova falhando (inclusive timeout de `active`) é exit 3: o `3` fica sem mapping
no manifesto de propósito, então o executor trata como `failure` e roda o
`gateway-restart-rollback`. O `--smoke` é só leitura: recheca `active`, confere que o
`MainPID` bate com o `mainpid_depois` do estado (sem estado, avisa em stderr e segue) e
repete as três provas, terminando com `SMOKE OK`.

## gateway-restart-rollback

Devolve a unit `hermes-gateway` ao estado `active` quando o `gateway-restart` a deixou
parada. É idempotente: se `is-active` já é `active`, imprime `ROLLBACK JA APLICADO` e sai 0
**sem** reiniciar nada. Caso contrário roda `systemctl --user start <unit>`, espera
`active`, prova `MainPID` + a linha `PATH` de `/proc/<pid>/environ` + `fleet_guard_path
--check` (`^ok: `); falha ⇒ exit 3. Mesmo guard de cgroup e mesmo preflight de perfil do
script principal (o `start` dentro da unit também seria fatal).

```
/bin/bash ops/runbooks/gateway-restart-rollback.sh --dry-run
/bin/bash ops/runbooks/gateway-restart-rollback.sh
/bin/bash ops/runbooks/gateway-restart-rollback.sh --smoke
```

## oompolicy-continue

Troca o `OOMPolicy` da unit de usuário do gateway para `continue` **sem reiniciar
nada**: cria um drop-in novo (`<dropin-dir>/<unit>.service.d/oompolicy.conf`) e aplica
só com `systemctl --user daemon-reload`. A unit continua o mesmo processo — as provas
exigem `MainPID` e `NRestarts` iguais aos de antes, `ActiveState=active`, `OOMPolicy=
continue` e `DropInPaths` igual ao conjunto anterior **mais** o drop-in novo. Assim a
morte de um filho por OOM não derruba mais o gateway inteiro.

Antes de escrever, o script lê `LoadState`, `ActiveState`, `MainPID`, `NRestarts`,
`OOMPolicy`, `DropInPaths` e `FragmentPath`; aborta (exit 2) se a unit não estiver
`loaded` + `active`, ou se **outra** unit de usuário tiver `NeedDaemonReload=yes` (o
`daemon-reload` aplicaria a mudança dela sem autorização). O drop-in tem a primeira
linha como marcador (`# gerenciado por ops/runbooks/oompolicy-continue.sh — nao edite
a mao`); se o arquivo já existir idêntico não é reescrito e o `daemon-reload` não é
repetido (`ja aplicado`), se existir sem o marcador o script aborta sem sobrescrever.

Flags: `--unit` (default `hermes-gateway`), `--dropin-dir` (default
`${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user`), `--state-dir` (default
`$HERMES_HOME/.state`, `HERMES_HOME` default `/home/beesy/.hermes`), `--card`,
`--dry-run` e `--smoke`. Perfil em `RUNBOOK_PROFILE` (default `prod`, só `lab|prod`):
`lab` recusa `--dropin-dir`/`--state-dir` sob `/home/beesy/.config` ou
`/home/beesy/.hermes`; `prod` exige `--dropin-dir` sob `/home/beesy/.config`.

```
/bin/bash ops/runbooks/oompolicy-continue.sh --dry-run
/bin/bash ops/runbooks/oompolicy-continue.sh
/bin/bash ops/runbooks/oompolicy-continue.sh --smoke
```

O estado vai para `<state-dir>/oompolicy-continue.<profile>.json` (escrito assim que o
drop-in existe, com `oompolicy_depois: null`, e reescrito após a prova verde) com
`script_sha256`, `unit`, `dropin_path`, `dropin_paths_antes`, `oompolicy_antes`,
`oompolicy_depois`, `mainpid_antes`, `mainpid_depois`, `nrestarts_antes`,
`nrestarts_depois`, `card` e `applied_at`. A última linha da stdout é o recibo
`{"runbook": "oompolicy-continue", "verdict": "ok", "oompolicy": "continue", ...}`.
Prova reprovada é exit 3 (o `3` fica sem mapping no manifesto de propósito, então o
executor trata como `failure` e roda o `oompolicy-continue-rollback`). O `--smoke` é
só leitura: exige o estado, confere `script_sha256` contra o script atual,
`OOMPolicy=continue`, `MainPID == mainpid_depois`, `active` e o drop-in em
`DropInPaths`, terminando com `SMOKE OK`. **Nenhum caminho chama restart/start/stop.**

## oompolicy-continue-rollback

Remove **só** `<dropin-dir>/<unit>.service.d/oompolicy.conf` (e apenas se a primeira
linha for o marcador; arquivo de outra origem aborta com exit 2 e não é apagado) e
aplica com `systemctl --user daemon-reload` **uma vez** — nunca reinicia a unit. As
provas exigem `OOMPolicy` de volta ao esperado (`oompolicy_antes` do estado quando
existe, senão `--esperado`, default `stop`), `MainPID` de antes, `NRestarts`
inalterado, `ActiveState=active` e `DropInPaths` igual ao conjunto de antes. Também
usa o mesmo preflight de perfil e de recarga pendente de outra unit. É idempotente:
sem estado e sem drop-in imprime `ROLLBACK JA APLICADO` e sai 0 sem `daemon-reload`.
No sucesso o estado de ida é renomeado para `*.rolled-back.<ts>.json` (não apagado).

```
/bin/bash ops/runbooks/oompolicy-continue-rollback.sh --dry-run
/bin/bash ops/runbooks/oompolicy-continue-rollback.sh
/bin/bash ops/runbooks/oompolicy-continue-rollback.sh --smoke
```

## Exit codes

| código | significado | efeito no executor |
|---|---|---|
| 0 | ok | sucesso |
| 2 | precondição/abort | `aborted` |
| 3 | falha operacional | `failure` → dispara o `rollback` do manifesto |

Os manifestos mapeiam só `0: ok` e `2: aborted`. O `3` fica **sem mapping de propósito**:
o executor trata o código não mapeado como `failure` e roda o runbook de rollback. Mapear
`3: unrecovered` faria o executor encerrar sem rollback, deixando a frota pausada e sem
sinal de recuperação automática.

## Smoke

O smoke roda no mesmo ref do PR e detecta o que o runbook promete:

- **Kanban:** `boards create`, `create` com `owner/repo` recusa com exit 2 (placeholder de
  documentação), `create` com repo real cria a tarefa, `complete --result smoke` sem PR
  falha, e `show --json` confirma `status` não-terminal e `last_failure_error` contendo
  `PR acceptance missing`.
- **Hooks:** `hooks test pre_tool_call` executa um hook que bloqueia (`smoke deny`) e um
  silencioso (contribui nada); `hooks test pre_llm_call` pós-resume sem hooks.
- **Pós-resume:** `--version`, `kanban list`, `hooks test pre_llm_call`.

O smoke usa `HERMES_KANBAN_HOME` descartável sob o state-dir e um `HERMES_HOME` temporário
só para os hooks, para não sobrescrever o `config.yaml` da frota. A última linha é
`SMOKE OK`; qualquer falha imprime `SMOKE FAIL` e sai 3.

## Estado e segurança

Estado em `<state-dir>/troca-origem.<profile>.json` (default `$PWD/.state`), com fase,
origin anterior, pin, `head_before`/`head_after`, `applied_at` e `script_sha256`. O smoke
aborta (2) se o script no workdir divergir do `RUNBOOK_SHA256` (sha do manifesto) ou do
sha gravado no estado — protege contra rodar uma versão diferente da que foi executada.

O gate de `script_sha256` é **fail-closed** nos dois caminhos que o leem: `--smoke` e o `--apply`
idempotente abortam com exit 2 quando o estado não tem o campo (estado artesanal/legado), em vez de
seguir sem comparar. A mensagem imprime o sha atual do script e as duas saídas: gravar
`script_sha256=<sha>` no estado ou apagar o arquivo para refazer o `apply` do zero. Não há caminho que
pule a comparação em silêncio.

Nunca use `hermes update --force`: os scripts não passam essa flag. O perfil `lab` recusa
o home da frota (`/home/beesy/.hermes`) e `prod` exige esse home, evitando mutar a frota
com o perfil errado.
