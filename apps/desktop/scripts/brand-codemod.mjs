#!/usr/bin/env node
// Troca o nome de marca VISÍVEL do app desktop: "Hermes" / "Hermes Agent" -> "bee.bot".
//
// Não toca em: chaves de i18n, nomes de pasta/pacote (@hermes/*), ids, env vars
// (HERMES_*), URLs, caminhos (~/.hermes, Hermes.app), canais ipc e comentários.
//
// Como decide: tokeniza o arquivo e só reescreve dentro de literais de string
// (inclui template literal, pulando ${...}) e de texto JSX. Identificadores,
// chaves de objeto e comentários não são literais de string, então ficam
// intactos por construção. Dentro de um literal, cada ocorrência da palavra
// ainda passa por um guarda: se está colada a / @ ~ . _ - (caminho, pacote,
// extensão), fica como está.
//
// Uso:
//   node codemod-brand.mjs --root <dir> [--root <dir2> ...] [--apply] [--report <arq.json>]
// Sem --apply é dry-run.

import { readFileSync, readdirSync, writeFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

const argv = process.argv.slice(2)
const roots = []
for (let i = 0; i < argv.length; i++) if (argv[i] === '--root') roots.push(argv[++i])
const APPLY = argv.includes('--apply')
const ri = argv.indexOf('--report')
const REPORT = ri === -1 ? null : argv[ri + 1]
if (!roots.length) {
  console.error('faltou --root <dir>')
  process.exit(2)
}

const BRAND = /\bHermes(?: Agent| Desktop)?\b/g

function renameGuarded(s) {
  return s.replace(BRAND, (m, off) => {
    const before = s[off - 1]
    const after = s[off + m.length]
    if (before && /[/@~_-]/.test(before)) return m
    if (after && /[_-]/.test(after)) return m
    // "Hermes.app" / "Hermes.com" é caminho ou domínio; "Hermes." de fim de frase não é.
    if (after === '.' && /[A-Za-z0-9]/.test(s[off + m.length + 1] || '')) return m
    return 'bee.bot'
  })
}

const SKIP_DIR = /(^|\/)(node_modules|dist|dist-exe|build|out|coverage|\.git)(\/|$)/
const SOURCE_FILE = /\.(ts|tsx|js|jsx|mjs|cjs)$/

function walk(dir, acc) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (SKIP_DIR.test(p)) continue
    const st = statSync(p)
    if (st.isDirectory()) walk(p, acc)
    else if (SOURCE_FILE.test(name)) acc.push(p)
  }
  return acc
}

// ---- tokenizador: devolve os trechos de literal de string -----------------
function literals(text) {
  const spans = []
  const lineAt = (pos) => text.slice(0, pos).split('\n').length

  const readString = (at) => {
    const q = text[at]
    let j = at + 1
    const start = j
    while (j < text.length) {
      if (text[j] === '\\') {
        j += 2
        continue
      }
      if (text[j] === q) break
      if (text[j] === '\n' && q !== '`') break
      j++
    }
    spans.push({ start, end: Math.min(j, text.length) })
    return j + 1
  }

  const readTemplate = (at) => {
    let j = at + 1
    let seg = j
    while (j < text.length) {
      if (text[j] === '\\') {
        j += 2
        continue
      }
      if (text[j] === '`') {
        spans.push({ start: seg, end: j })
        return j + 1
      }
      if (text[j] === '$' && text[j + 1] === '{') {
        spans.push({ start: seg, end: j })
        j = readCode(j + 2, true)
        seg = j
        continue
      }
      j++
    }
    spans.push({ start: seg, end: j })
    return j
  }

  // lê código; com stopAtBrace, para depois do } que fecha o ${...}
  const readCode = (at, stopAtBrace) => {
    let j = at
    let depth = 0
    while (j < text.length) {
      const c = text[j]
      if (c === '/' && text[j + 1] === '/') {
        const nl = text.indexOf('\n', j)
        j = nl === -1 ? text.length : nl
        continue
      }
      if (c === '/' && text[j + 1] === '*') {
        const e = text.indexOf('*/', j + 2)
        j = e === -1 ? text.length : e + 2
        continue
      }
      if (c === "'" || c === '"') {
        j = readString(j)
        continue
      }
      if (c === '`') {
        j = readTemplate(j)
        continue
      }
      if (stopAtBrace) {
        if (c === '{') depth++
        else if (c === '}') {
          if (depth === 0) return j + 1
          depth--
        }
      }
      j++
    }
    return j
  }

  readCode(0, false)
  spans.lineAt = lineAt
  return spans
}

// literal é chave de objeto? (seguido de ':' e em posição de chave)
function isKeyAt(text, span) {
  let j = span.end + 1
  while (j < text.length && /\s/.test(text[j]) && text[j] !== '\n') j++
  if (text[j] !== ':' || text[j + 1] === ':') return false
  let k = span.start - 1
  while (k >= 0 && /[ \t]/.test(text[k])) k--
  if (k < 0) return true
  return ['{', ',', '\n', '('].includes(text[k])
}

const JSX_TEXT = />([^<>{}]+)</g

const changes = []
const kept = []

function processFile(file, rel, text) {
  const spans = literals(text)
  const lineAt = spans.lineAt
  let out = ''
  let cursor = 0
  let edits = 0

  for (const span of spans) {
    const body = text.slice(span.start, span.end)
    if (!/\bHermes\b/.test(body)) continue
    if (isKeyAt(text, span)) {
      kept.push(`${rel}:${lineAt(span.start)}  (chave) ${body.slice(0, 90)}`)
      continue
    }
    const replaced = renameGuarded(body)
    if (replaced === body) {
      kept.push(`${rel}:${lineAt(span.start)}  (técnico) ${body.slice(0, 90)}`)
      continue
    }
    out += text.slice(cursor, span.start) + replaced
    cursor = span.end
    changes.push({
      file: rel,
      line: lineAt(span.start),
      note: 'string',
      from: body.slice(0, 110),
      to: replaced.slice(0, 110),
    })
    edits++
  }
  out += text.slice(cursor)

  if (/\.tsx$/.test(file) && /\bHermes\b/.test(out)) {
    out = out.replace(JSX_TEXT, (whole, body) => {
      if (!/\bHermes\b/.test(body)) return whole
      if (/[=()[\]]/.test(body)) return whole
      const replaced = renameGuarded(body)
      if (replaced === body) return whole
      changes.push({ file: rel, line: 0, note: 'jsx', from: body.trim().slice(0, 110), to: replaced.trim().slice(0, 110) })
      edits++
      return '>' + replaced + '<'
    })
  }

  return { out, edits }
}

let scanned = 0
let edited = 0
for (const root of roots) {
  for (const file of walk(root, [])) {
    const rel = relative(root, file)
    const text = readFileSync(file, 'utf8')
    if (!/\bHermes\b/.test(text)) continue
    scanned++
    const { out, edits } = processFile(file, rel, text)
    if (edits === 0) continue
    edited++
    if (APPLY) writeFileSync(file, out)
  }
}

const payload = { roots, apply: APPLY, files_with_hermes: scanned, files_edited: edited, replacements: changes.length, changes, kept }
if (REPORT) writeFileSync(REPORT, JSON.stringify(payload, null, 1))

console.log(`apply=${APPLY} arquivos_com_Hermes=${scanned} arquivos_editados=${edited} trocas=${changes.length} mantidos=${kept.length}`)
for (const c of changes.slice(0, 12)) console.log(`  ${c.file}:${c.line} [${c.note}] ${c.from.slice(0, 55)} -> ${c.to.slice(0, 55)}`)
