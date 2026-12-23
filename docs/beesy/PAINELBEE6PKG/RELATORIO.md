# PAINELBEE6PKG — instalador pkg/painel-bee.sh (ressalva 8 do PR #130)

## Escopo

Entrega do instalador `pkg/painel-bee.sh` no repositório, fechando a ressalva 8 da revisão do
PR #130 (instalador ausente do HEAD e do histórico). Base: commit
`5de50900dc875e9e977e753cb0b06e05628157e2`, branch desta execução
`front/PAINELBEE6PKG-dev-5de5090a03f`.

## Origem e defeitos encontrados

O arquivo `/home/dev/bee-briefs/painel-bee.sh` (2.109 bytes, sha256
`ffabcdcdc1a27fd227474731c02f0b3cd849239623ceefe0feab95992ac8632a`) foi copiado byte a byte e
submetido ao ensaio exigido. O ensaio revelou três defeitos reais no original:

1. **`install` falhava com pacote válido (`rc=3`)**: a busca do `index.html` usava
   `find "$TMP" -maxdepth 3 -name index.html`. O caminho exigido,
   `apps/desktop/dist-webapp/index.html`, está na profundidade 4, então a busca não o encontrava
   e abortava com `ERRO: pacote sem index.html` (rc=3), sem instalar. Corrigido para validar
   exatamente `$TMP/apps/desktop/dist-webapp/index.html` e copiar essa árvore.
2. **Backup criado antes da validação**: o backup `.painel-bee-backup` era feito antes de
   extrair/validar o pacote. Num pacote sem `index.html` (rc=3), a árvore do app ficava com um
   backup residual. Movido para depois da validação, preservando o `dist-webapp` e sem criar
   backup em falha.
3. **`.sha256` ausente era ignorado**: sem `<pacote>.sha256`, `WANT` ficava vazio e o script
   seguia instalando (`rc=0`), contrariando o contrato de exigir o arquivo ao lado e conferir o
   sha (`rc=2`). Agora ausência ou arquivo vazio retorna `rc=2`.

Só esses pontos foram alterados; o restante do script (uso, rollback, status, manifest, mensagens)
foi mantido.

## Provas

### Sintaxe, hash e permissão

```
$ bash -n pkg/painel-bee.sh
bash -n rc=0

$ sha256sum pkg/painel-bee.sh
e8fb7193b5bbc2ed433401c5902b8a54989475a4c517ef203fc817e701198e9d  pkg/painel-bee.sh

$ shellcheck pkg/painel-bee.sh
shellcheck rc=0

$ git ls-files -s pkg/painel-bee.sh
100755 ca77f0f6d202dd56a8da731c54a619e5816c6017 0	pkg/painel-bee.sh
```

O sha256 do original byte a byte é
`ffabcdcdc1a27fd227474731c02f0b3cd849239623ceefe0feab95992ac8632a`; o sha do arquivo entregue
com as correções acima é
`e8fb7193b5bbc2ed433401c5902b8a54989475a4c517ef203fc817e701198e9d` (a correção altera os bytes,
conforme previsto no brief quando há defeito real).

### Ensaio em /tmp/painel6 (sem tocar em produção)

Montagem: app com `apps/desktop/dist-webapp/index.html` = `<title>Hermes</title>`; pacote
`test.tar.gz` com `apps/desktop/dist-webapp/index.html` = `<title>bee.bot</title>` e `.sha256` ao lado.

```
status antes:
sem manifest (tela de fabrica)
rc=0

install:
sha256 ok: c3a4a2c0178c293db1a77fa79c5ca8d7d888db91cc7bfbcb9c0e35ac2fc01492
instalado; backup da tela anterior em /tmp/painel6/app/.painel-bee-backup
rc=0
index.html: <title>bee.bot</title>
.painel-bee-backup criado; .painel-bee-manifest:
pacote=/tmp/painel6/pkg/test.tar.gz
sha256=c3a4a2c0178c293db1a77fa79c5ca8d7d888db91cc7bfbcb9c0e35ac2fc01492
instalado_em=2026-12-23T16:00:17-03:00
backup=/tmp/painel6/app/.painel-bee-backup

status depois:
instalado:
pacote=/tmp/painel6/pkg/test.tar.gz
sha256=c3a4a2c0178c293db1a77fa79c5ca8d7d888db91cc7bfbcb9c0e35ac2fc01492
instalado_em=2026-12-23T16:00:17-03:00
backup=/tmp/painel6/app/.painel-bee-backup
rc=0

rollback:
voltou para a tela anterior (/tmp/painel6/app/apps/desktop/dist-webapp)
rc=0
index.html: <title>Hermes</title>
.painel-bee-backup e .painel-bee-manifest apagados

sha errado (1 byte alterado no .sha256):
ERRO: sha256 nao confere (esperado f3a4a2c0178c293db1a77fa79c5ca8d7d888db91cc7bfbcb9c0e35ac2fc01492, obtido c3a4a2c0178c293db1a77fa79c5ca8d7d888db91cc7bfbcb9c0e35ac2fc01492)
rc=2
tree_unchanged=yes backup_exists=no

pacote sem apps/desktop/dist-webapp/index.html:
sha256 ok: ed4948f5ae9e4897c18074f109e3c898b2b31bb99f9c91a3c854e904175c6973
ERRO: pacote sem apps/desktop/dist-webapp/index.html
rc=3
tree_unchanged=yes backup_exists=no

sha ausente (extra):
ERRO: arquivo sha256 nao existe: /tmp/painel6/pkg2/noidx.tar.gz.sha256
rc=2
tree_unchanged=yes
```

### shellcheck

`/usr/bin/shellcheck` presente no host; `shellcheck pkg/painel-bee.sh` retornou `rc=0` sem avisos.

## Arquivos do commit

- `pkg/painel-bee.sh` (modo 100755)
- `docs/beesy/PAINELBEE6PKG/RELATORIO.md`
