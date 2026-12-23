# PAINELBEE7PKG — instalador aceita pacote com conteúdo na raiz (rc=3 no pacote real)

## Escopo

Conserto de `pkg/painel-bee.sh`: o endurecimento do PR #131 (head
`6e22b6f67ab3bde529f84441e1bbe01b2a7b9f6d`) passou a exigir o caminho exato
`$TMP/apps/desktop/dist-webapp/index.html` e, com isso, **recusou o pacote que nós mesmos
entregamos** (PR #130), que traz o conteúdo do `dist-webapp` na raiz do tar. Este commit faz o
`install` aceitar os **dois formatos** e continuar recusando pacote sem tela. Base: `6e22b6f6`,
branch `front/PAINELBEE7PKG-dev-6e22b6fc3e3`.

## O defeito

O pacote real `painel-bee-webapp-58297dbb0c2d.tar.gz` (22.692.835 B, sha256
`633b0b7dd0cae87c15f6e92d9bec259cc5945683b09084974f03b57c49a7b291`) tem como primeiras entradas
`./`, `./index.html`, `./hermes.png`, `./.hermes-product`, `./ds-assets/` — ou seja, **não** existe
`apps/desktop/dist-webapp/` dentro dele. A validação do PR #131 só olhava esse caminho e abortava
com `rc=3`.

## A correção (só a validação do conteúdo muda)

```bash
if [ -f "$TMP/apps/desktop/dist-webapp/index.html" ]; then
  INNER="$TMP/apps/desktop/dist-webapp"
elif [ -f "$TMP/index.html" ]; then
  INNER="$TMP"
else
  echo "ERRO: pacote sem index.html (nem em apps/desktop/dist-webapp/ nem na raiz)" >&2; exit 3
fi
```

Nada mais foi tocado. O restante do endurecimento do PR #131 foi preservado: `rc=2` quando o
`.sha256` não existe ou está vazio, `rc=2` para sha divergente, backup feito **depois** da
validação, manifest com `pacote/sha256/instalado_em/backup`. `rollback` e `status` não mudaram.

## Provas (ensaio em diretório temporário, nada de produção)

`bash -n` e `shellcheck` limpos:

```
$ bash -n pkg/painel-bee.sh   → rc=0
$ shellcheck pkg/painel-bee.sh → rc=0
$ sha256sum pkg/painel-bee.sh
517fb1e6b6f52aea207fb1e209841634002cd55d4ae1d1b3767fb36669a707d2  pkg/painel-bee.sh
$ git ls-files -s pkg/painel-bee.sh
100755 ca77f0f6d202dd56a8da731c54a619e5816c6017 0	pkg/painel-bee.sh
```

### 1) `bash -n`

```
rc=0
```

### 2) tarball com conteúdo na raiz (`tar -czf pkg.tar.gz -C <dir> .`)

```
sha256 ok: eba56275097e479af8a09201f954a4c5a97a1c4d025ab44bd4c4c34de403df4f
instalado; backup da tela anterior em .../app2/.painel-bee-backup
rc=0
index.html destino: <title>bee.bot</title>
manifest:
pacote=.../p2/pkg.tar.gz
sha256=eba56275097e479af8a09201f954a4c5a97a1c4d025ab44bd4c4c34de403df4f
instalado_em=2026-12-23T16:05:31-03:00
backup=.../app2/.painel-bee-backup
```

### 3) pacote real do PR #130 — o caso que reprovou o #131

Pacote copiado para o temp com o sidecar renomeado para `<pacote>.sha256` (o original chama-se
`...58297dbb0c2d.sha256`); sha do arquivo conferido idêntico ao do host
(`633b0b7d…`). `app_dir` temporário montado com `apps/desktop/dist-webapp/index.html` de fábrica
(`<title>fabrica</title>`):

```
sha256 ok: 633b0b7dd0cae87c15f6e92d9bec259cc5945683b09084974f03b57c49a7b291
instalado; backup da tela anterior em .../app3/.painel-bee-backup
rc=0
index.html destino: <title>bee.bot</title>
manifest:
pacote=.../p3/real.tar.gz
sha256=633b0b7dd0cae87c15f6e92d9bec259cc5945683b09084974f03b57c49a7b291
instalado_em=2026-12-23T16:05:32-03:00
backup=.../app3/.painel-bee-backup
```

### 4) tarball com prefixo `apps/desktop/dist-webapp/`

```
sha256 ok: babf574f79e3e87f8a390862b114d8fd5b18bd769021f2c2f422251d1866ce93
instalado; backup da tela anterior em .../app4/.painel-bee-backup
rc=0
index.html destino: <title>bee.bot</title>
```

### 5) sha errado → `rc=2`, árvore intacta

```
ERRO: sha256 nao confere (esperado deadbeef…, obtido a5551031c35ac491fdd8ac788889962aaacb77df055399f5cf29d667418c36be)
rc=2
arvore intacta: SIM (backup=nao)
```

### 6) `.sha256` ausente → `rc=2`, árvore intacta

```
conteudo p6: pkg.tar.gz        # sem sidecar
ERRO: arquivo sha256 nao existe: .../p6/pkg.tar.gz.sha256
rc=2
arvore intacta: SIM
```

### 7) pacote sem `index.html` em nenhum dos dois lugares → `rc=3`, árvore intacta

```
sha256 ok: f0a7a077140913dac96921e090986814a510c08a316f1954ca3f98dd7964c58a
ERRO: pacote sem index.html (nem em apps/desktop/dist-webapp/ nem na raiz)
rc=3
arvore intacta: SIM (backup=nao)
```

### 8) `rollback` após install bem-sucedido

```
sha256 ok: a5551031c35ac491fdd8ac788889962aaacb77df055399f5cf29d667418c36be
instalado; backup da tela anterior em .../app8/.painel-bee-backup
install rc=0
index.html apos install: <title>bee.bot</title>
voltou para a tela anterior (.../app8/apps/desktop/dist-webapp)
rollback rc=0
index.html apos rollback: <title>fabrica</title>
backup: apagado | manifest: apagado
```

## Arquivos do commit

- `pkg/painel-bee.sh` (modo 100755)
- `docs/beesy/PAINELBEE7PKG/RELATORIO.md`
