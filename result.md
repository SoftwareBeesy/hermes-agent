# GWRB1 (dev) — runbook `gateway-restart` + rollback para o gateway da frota

## Resumo

Par de runbooks para o único caminho aprovado de reinício do gateway da frota (58 perfis sob a
unit de usuário `hermes-gateway`):

- `gateway-restart` reinicia a unit, espera `active` com `MainPID` novo e **prova na mesma
  execução** que o processo novo subiu com o guard de PATH da frota ativo (`fleet_guard_path
  --check` → `^ok: `). Guarda o estado e emite recibo JSON na última linha da stdout.
- `gateway-restart-rollback` devolve a unit a `active` se o restart a deixou parada; é
  idempotente (`ROLLBACK JA APLICADO` sem reiniciar) e repete as mesmas provas.

Ambos recusam rodar de dentro da própria unit alvo (guard de cgroup), porque o restart
mataria o runbook e o executor.

Branch local `front/GWRB1-dev-4699b6ba0e4`, base `4699b6bd2fe211b630e632e050915e3ac738df0f`
(`release/v0.23.5.1`), commit na branch atual sem push/PR, conforme o runner.

## Entregáveis

| Arquivo | Papel |
|---|---|
| `ops/runbooks/gateway-restart.sh` | script do runbook principal |
| `ops/runbooks/gateway-restart.runbook.yaml` | manifesto (args, exit_codes, smoke, rollback) |
| `ops/runbooks/gateway-restart-rollback.sh` | rollback idempotente |
| `ops/runbooks/gateway-restart-rollback.runbook.yaml` | manifesto do rollback |
| `ops/runbooks/README.md` | 2 seções novas (`## gateway-restart`, `## gateway-restart-rollback`) |
| `tests/ops/test_gateway_restart.py` | teste de comportamento (dublês `systemctl`/`python3`) |
| `.github/beesy-ci-targets/hermes-gwrestart.txt` | alvo de CI com o arquivo de teste |

`sha256` gravado nos manifestos:

```
e0b9830b80fa700b59010b8892bcce046e2874af7f21a5418bf4b7a8d70f4be6  gateway-restart.sh
723664190806378cacbd55995705573de54b6aeef1b3f7b8db8575f221ecc841  gateway-restart-rollback.sh
```

## Contrato

Executor: `/bin/bash ops/runbooks/gateway-restart.sh <flags>`.

- **apply** (sem `--dry-run`/`--smoke`): `systemctl --user restart <unit>` → espera `active` +
  `MainPID` novo (timeout `--timeout-espera`, default 60s) → provas → estado → recibo.
- **`--dry-run`**: imprime linhas `plano: ...` (unit, `mainpid_atual`, `cgroup`, caminho do guard,
  os 3 passos) e sai 0 sem mutar nada.
- **`--smoke`**: só leitura e idempotente; confere `active` e que o `MainPID` bate com o
  `mainpid_depois` do estado (sem estado, avisa em stderr e segue), repete as provas e termina com
  `SMOKE OK` (última linha).
- Flags: `--unit`, `--install-dir`, `--hermes-home`, `--timeout-espera`, `--card`, além de
  `--dry-run`/`--smoke`.

Provas (todas rodam na própria execução do apply):

1. `systemctl --user show` → `ActiveState=active` e `MainPID > 0`.
2. linha `PATH=` de `/proc/<MainPID>/environ`.
3. `fleet_guard_path --check` (rc 0 e `^ok: `).

Estado: `<hermes-home>/.state/gateway-restart.<RUNBOOK_PROFILE|prod>.json` com `unit`,
`mainpid_antes`, `mainpid_depois`, `active_enter`, `path_do_gateway`, `fleet_guard_check`, `card`,
`at`.

Recibo (última linha da stdout no apply/ok): JSON com `runbook`, `verdict`, `mainpid_antes`,
`mainpid_depois`, `path_do_gateway`, `fleet_guard_check`, `card`.

Streams: `log()` → stderr; `plano:` (dry-run) → stdout; `SMOKE OK`/recibo → stdout (recibo por
último). Falha de prova ⇒ exit 3.

Exit codes: `0` ok, `2` precondição/abort, `3` falha operacional. Nos manifestos só `0` e `2` são
mapeados de propósito: o `3` fica sem mapping, vira `failure` no executor e dispara o
`gateway-restart-rollback`.

## Guard de cgroup

Se o processo atual roda **dentro** da unit alvo (`.../<unit>.service`), `systemctl --user
restart` mata o runbook e o executor (`KillMode=mixed` + `ExecStop`/`systemd_stop_mark`/
`cgroup_cleanup` + `TimeoutStopSec=70`) antes do smoke. O script recusa com exit 2 e ensina a rodar
de unit transiente. O rollback tem o mesmo guard (o `start` dentro da unit também seria fatal).

O cgroup é lido de `GATEWAY_RESTART_SELFCGROUP` quando a variável existe (arquivo de uma ou mais
linhas no formato de `/proc/self/cgroup` — seam de teste), senão de `/proc/self/cgroup`. Em CI não
há gateway real rodando, então o guard só é exercitado por esse seam; em produção o
`/proc/self/cgroup` real decide.

Ordem do preflight (apply): perfil → guard de cgroup → `LoadState=loaded` → existência do guard de
PATH. `--dry-run`/`--smoke` medem o cgroup (e imprimem no log) mas não abortam por ele.

## Decisões e desvios

- **`python3` do PATH vs `/usr/bin/python3`.** O brief pedia `/usr/bin/python3` para o `--check`,
  mas o teste precisa que um dublê `python3` no `PATH` intercepte a prova. O script usa `python3`
  do `PATH` **só** para o `fleet_guard_path --check` (o dublê intercepta) e `/usr/bin/python3`
  (`PY_INTERNAL`) para os helpers internos (realpath do perfil, JSON de estado e recibo), evitando
  colisão com um Python de venv/dublê no `PATH`. Desvio registrado aqui.
- **`--dry-run` no host precisa de `--install-dir "$PWD"`.** A instalação default da frota
  (`/home/beesy/.hermes/hermes-agent`) não existe neste host de dev; o dry-run e o smoke resolvem
  o guard a partir de `--install-dir`.
- **`pytest.mark.spawns_gateway_lookalike`.** `tests/conftest.py` lê `systemctl --user
  restart/start hermes-gateway` no argv como spawn de gateway real. O teste dirige uma unit stub
  via `systemctl` falso no `PATH` e colhe os próprios `sleep`; o marcador documenta isso.
- O teste roda o script como o executor (`/bin/bash <script> <flags>`), com `PATH` mínimo e
  `systemctl`/`python3` dublês; nada de `sudo`, rede ou `~/.hermes` real.

## Provas executadas

Sintaxe:

```
$ bash -n ops/runbooks/gateway-restart.sh; echo "main rc=$?"
main rc=0
$ bash -n ops/runbooks/gateway-restart-rollback.sh; echo "rollback rc=$?"
rollback rc=0
```

Dry-run (host de dev, guard resolvido do próprio checkout):

```
$ bash ops/runbooks/gateway-restart.sh --dry-run --install-dir "$PWD" \
    --hermes-home "$TMPH" --unit hermes-gateway
cgroup medido: /user.slice/user-1001.slice/session-180407.scope
plano: unit=hermes-gateway
plano: mainpid_atual=0
plano: cgroup=/user.slice/user-1001.slice/session-180407.scope
plano: fleet_guard_path=/srv/bee-data/dev/bee-runs/GWRB1-dev/tools/environments/fleet_guard_path.py
plano: 1. systemctl --user restart hermes-gateway
plano: 2. aguarda active + MainPID novo por ate 60s
plano: 3. provas: show MainPID/ActiveState, PATH de /proc/<pid>/environ, fleet_guard_path --check
DRY-RUN: nada foi mutado
rc=0
```

```
$ bash ops/runbooks/gateway-restart-rollback.sh --dry-run --install-dir "$PWD" \
    --hermes-home "$TMPH" --unit hermes-gateway
...
plano: 1. se is-active != active: systemctl --user start hermes-gateway
...
DRY-RUN: nada foi mutado
rc=0
```

Guard de cgroup (seam, aborta sem restart):

```
$ GATEWAY_RESTART_SELFCGROUP="$CF" bash ops/runbooks/gateway-restart.sh --apply \
    --install-dir "$PWD" --hermes-home "$TMPH" --unit hermes-gateway
ABORTADO: este processo roda dentro de hermes-gateway.service (cgroup /user.slice/user-1000.slice/user@1000.service/app.slice/hermes-gateway.service); o restart mataria o runbook e o executor. Rode de unit transiente: systemd-run --user --collect --unit=gw-restart-<ts> /usr/local/bin/runbook-exec ...
rc=2
```

Testes (runner canônico, `HOME` descartável como no CI — sem um `~/.hermes` real):

```
$ HOME=<scratch-home> scripts/run_tests.sh tests/ops/test_gateway_restart.py -q
[100.0% |    10/~10 | ✓11 | ✗ 0] ✓ tests/ops/test_gateway_restart.py (11✓, 2.6s)
=== Summary: 1 files, 11 tests passed, 0 failed (100% complete) in 2.7s (16 workers) ===
rc=0
```

Cobrem: dry-run sem restart; apply verde com recibo/`mainpid_antes`→`mainpid_depois`/PATH do
processo/`ok: `; smoke `SMOKE OK`; guard de cgroup exit 2; falha do `--check` exit 3; rollback
no-op quando `active`; rollback que dá `start` numa unit parada; schema dos dois manifestos;
`sha256` do manifesto igual ao do script; alvo de rollback existente.

Lint do teste:

```
$ uv run --frozen --group dev ruff check tests/ops/test_gateway_restart.py
All checks passed!
```

## Notas de ambiente

- Com o `HOME` real desta máquina, o runner de testes encontra o `tests/home_io_guard.py` recusando
  um `os.stat` do próprio pytest sob `~/.hermes/installs/.../venv/...` (artefato conhecido da base,
  ver `result.md` anterior). Com `HOME` descartável, os 11 testes passam — equivalente ao CI sem
  `~/.hermes` real.
- `systemctl --user show hermes-gateway -p LoadState` = `LoadState=loaded`; `MainPID=0`,
  `ActiveState=inactive` (gateway parado neste host). Por isso o apply real **não** foi executado
  aqui: só dry-run, guard e testes com dublês.
- Não foi feito push, PR, troca de branch, `sudo`, nem toque em `/home/beesy/.hermes` real.

Entrega: runbook gateway-restart + rollback + teste, pronto para revisão
