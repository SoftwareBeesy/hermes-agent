# ADOPTRETRY1 — recibo

O worker gerenciado deixa de morrer no primeiro `owner_unavailable` do `worker.adopt`: ele espera
o dono (multiplexer iniciando, reiniciando ou momentaneamente ocupado) por até 60 s, com backoff
crescente e ticket novo a cada tentativa. Depois disso, o erro final diz o veredito real, quantas
tentativas houve e quanto tempo passou. Um multiplexer lento passa a ser `starting`, nunca `absent`.

## Base / referência

- BASE: `002fb070351d25b622c489dadad732c3d213f8b8`
- Branch: `front/ADOPTRETRY1-dev-002fb071654`
- HEAD das provas: `002fb070351d25b622c489dadad732c3d213f8b8` (working tree com as edições do card)

## Diagnóstico (medido)

- `agent/runtime_session_store.py:180` (base) levantava `WorkerPersistenceError('owner_unavailable')`
  na primeira descoberta não-pronta. O `__call__` só re-dialava com link já aberto; abrir não tinha
  segunda chance.
- `hermes_cli/gateway_runtime.py:247-249` (base) engolia **todo** `OSError`, `ValueError` e
  `TypeError` da multiplexer em `return None`: `TimeoutError`/EAGAIN do socket raiz viravam
  `absent`, e `ensure_gateway_runtime` então iniciava um segundo dono.
- O ticket de adoção é de uso único e TTL curto; o retry removido em `c91bd232c0` reusava o ticket.
  Por isso cada tentativa refaz descoberta + ticket + dial.

## Conserto

### `agent/runtime_session_store.py`

- `_WORKER_ADOPT_OPEN_BUDGET_S = 60.0`, base 0.25 s, teto 1.0 s, jitter em
  `[delay*0.5, delay]`.
- `_open_for_adoption()`: só `worker.adopt` abre sob o orçamento. Cada tentativa chama
  `_connection()` de novo (descoberta, ticket novo, dial); falha deixa link/ticket para trás.
- Transitórios: `TimeoutError`, `BlockingIOError`/EAGAIN, `ConnectionRefusedError`,
  `FileNotFoundError`, `ConnectionResetError`/`ConnectionError`; veredito de descoberta
  `state in {absent, starting}` ou `reason_code in {control_timeout, multiplexer_slow,
  runtime_exited}`.
- Permanentes (falham na primeira): `authorization`/`PermissionError`, `profile_parked`,
  `profile_mismatch`, `update_fenced`, `foreign_stale_lock`, `runtime_protocol`,
  `invalid_control_peer`, `draining` sem endpoint, `synchronous_self_rpc`,
  `synchronous_rpc_on_event_loop` e qualquer resposta de erro do dono.
- Depois que a requisição foi escrita não há replay: `__call__` continua com um único redial só
  para link já aberto.
- `should_stop` (opcional) é checado no topo e antes do sleep; Stop vira
  `owner_unavailable: ... reason_code=worker_stopped` em <3 s.
- Erro final: `owner_unavailable: state=<state> reason_code=<reason|none> attempts=<n>
  elapsed_s=<x.xx>`, com atributos `.state/.reason_code/.attempts/.elapsed_s`.
  `synchronous_self_rpc` mantém a mensagem nua (sem prefixo) e recebe os atributos.

### `agent/managed_worker.py`

- `WorkerControls` é criado antes do `WorkerRPC` e `should_stop=controls.stopped.is_set` entra no
  RPC; o leitor de controles (`managed-controls`) já está ativo. `register_gateway_notify` continua
  depois da política restaurada (mesma posição).

### `hermes_cli/gateway_runtime.py`

- `_served_by_multiplexer`: `(TimeoutError, BlockingIOError)` →
  `GatewayDiscovery("starting", reason_code="multiplexer_slow", detail=<classe>)`;
  `(FileNotFoundError, ConnectionRefusedError)` → `None` (ausente de verdade); demais
  `DiscoveryError`/`OSError`/`ValueError`/`TypeError` → `None`.
- `discover_gateway_endpoint`: EAGAIN no socket primário →
  `inaccessible`/`control_timeout` (mesmo tratamento do timeout).

## Auditoria dos chamadores (nenhum inicia dono a partir do veredito)

| Chamador | Antes | Depois |
|---|---|---|
| `tui_gateway/methods_groups_forward.py` (`_LOCAL_STATES :43`, `_TRANSIENT_STATES :45`, `READY_WAIT_S :47`, espera `:85-92`) | `absent`/`incompatible` locais; `starting`/`draining` esperam ≤20 s | multiplexer lento vira `starting`: espera o mesmo limite, sem iniciar gateway |
| `web_server_sessions` | `starting` re-raise | 503 `owner_unavailable`; sem espera e sem start |
| `scheduler_gateway_gate` | segura qualquer não-`ready` | igual; lento continua segurado |
| `session_hosted_member_homes` | checa `state == 'absent'` | lento não é mais `absent`: conservador, sem start |
| `webapp_launcher` sign-out | espera limitada em `starting` | igual |
| `ensure_gateway_runtime` | EAGAIN raiz virava `absent` → spawn | `starting` → espera; no deadline `starting/deadline`; sem spawn/job (teste k) |
| `owner_forward`, `session_hosted_transport`, `gateway_runtime_attach`, cron | não iniciam dono pelo veredito | inalterado |

## Provas (comando + saída + exit code)

Interprete: test env pinado (`.../test-environment/.../venv`, Python 3.14.9); `ruff 0.15.22`
(o `pyproject.toml:574` pede essa versão; o ruff do sistema é 0.17.5 e não foi usado).

1. `ruff check agent/runtime_session_store.py agent/managed_worker.py hermes_cli/gateway_runtime.py
   tests/agent/test_worker_adopt_startup_wait.py tests/hermes_cli/test_gateway_runtime_multiplexer_slow.py`
   → `All checks passed!`, EXIT=0.
2. `python3 scripts/boundary_lint.py` → `module_to_core: 760`, `core_to_module: 20`, EXIT=0.
3. `scripts/run_tests.sh tests/agent/test_worker_adopt_startup_wait.py` →
   `10 passed`, EXIT=0 (inclui o ensaio de 15 s real).
4. `scripts/run_tests.sh tests/hermes_cli/test_gateway_runtime_multiplexer_slow.py` →
   `6 passed`, EXIT=0.
5. Vizinhança agent (10 arquivos, 69 testes) → `69 passed`, EXIT=0.
6. Vizinhança `gateway_runtime` (8 arquivos, com o teste pré-existente abaixo deselecionado) →
   `141 passed, 10 skipped`, EXIT=0.
7. `tui_gateway`/bootstrap/sessão (5 arquivos) → `69 passed`, EXIT=0.

### Cobertura dos itens do card

| Item | Teste |
|---|---|
| (a) transitórios + tickets distintos | `test_transient_discovery_and_dial_failures_retry_with_fresh_tickets` |
| (b) EAGAIN ao mintar ticket | `test_eagain_while_minting_the_ticket_retries_and_adopts` |
| (c) permanentes sem espera | `test_permanent_failure_does_not_wait` (authorization, profile_parked, erro do dono) |
| (d) orçamento e texto/atributos | `test_absent_owner_exhausts_the_budget_and_names_the_verdict` |
| (e) drop após requisição não reenvia | `test_owner_drop_after_the_request_is_not_resent` |
| (f) Stop durante a espera | `test_stop_during_the_wait_ends_it_immediately` |
| (g) `worker.persist` não herda retry | `test_persist_does_not_inherit_the_adoption_retry_budget` |
| (h) ensaio do card, socket real fechado 15 s | `test_card_rehearsal_real_control_socket_closed_for_15s_then_adopts` |
| (i) multiplexer lento = starting | `test_slow_multiplexer_is_starting_not_absent` (timeout e EAGAIN) |
| (j) socket raiz fechado = absent | `test_closed_multiplexer_socket_stays_absent` |
| (k) `ensure` espera sem iniciar | `test_ensure_waits_for_a_slow_multiplexer_without_starting_anything` |
| (l) EAGAIN primário = control_timeout | `test_primary_control_backlog_is_a_control_timeout` |

### Prova por mutação (código de produção revertido ao BASE, testes novos mantidos)

- `tests/hermes_cli/test_gateway_runtime_multiplexer_slow.py` → **4 failed, 2 passed**:
  `test_slow_multiplexer... [error0/error1]`, `test_primary_control_backlog...` e
  `test_ensure_waits...` (`Failed: requested a gateway job`). Os 2 verdes são os guards de
  socket fechado = `absent` (comportamento que não deve mudar).
- `tests/agent/test_worker_adopt_startup_wait.py -k "not card_rehearsal"` → **6 failed, 3 passed**:
  sem retry, (a)/(b)/(d)/(f) falham; os 3 verdes são (c) erro do dono, (e) drop após envio e
  (g) persist — guards de não-regressão.
- Código restaurado; suítes verdes acima, EXIT=0.

## Desvio do item (a), de propósito

O card pede "descoberta falhando 2× e ≥3 tickets", mas o ticket só é mintado **depois** da
descoberta: descobrir falhando 2× nunca produz 3 tickets. O teste faz o caso coerente: 2
`TimeoutError` de descoberta, depois 2 `ConnectionRefusedError` após mintar o ticket, sucesso na
5ª tentativa → 3 tickets distintos e **um** `worker.adopt` no dono. O requisito real (retry
transitório com ticket novo, sem replay) fica provado.

## Resíduo conhecido

- `tests/hermes_cli/test_gateway_runtime_discovery.py::test_an_open_control_directory_names_its_path_and_mode`
  falha no BASE e no working tree neste host (diretório 0755: `lstat` do `control.sock` inexistente
  antes do check de modo). Não é regressão deste card; o arquivo foi rodado com esse teste
  deselecionado.
- Não rodei a suíte inteira; rodei os arquivos do card, a vizinhança de worker/sessão,
  `gateway_runtime`, `tui_gateway`, bootstrap e sessão web.
- `python3 scripts/check` sai 1 por débitos pré-existentes fora do card (`no-tmp` em
  `docs/beesy/recibos/WKSAFEPATH.md:85`; ruff em `hermes_cli/kanban_pr_acceptance.py` e outros;
  `blob-size`/`health` sem `merge-base`). Nenhum achado aponta para os arquivos deste card, e o
  ruff pinado neles + `boundary_lint` passam (acima).
