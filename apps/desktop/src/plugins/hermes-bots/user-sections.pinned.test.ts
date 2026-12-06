/**
 * Pinned is the outer band above the user's sections, not a section of its
 * own: a pinned bot leaves its section for the top block, so it is drawn
 * exactly once, and the rest of the roster still follows the suite → repo →
 * other → Unassigned order. With no pinned rows the block does not exist, and
 * without the predicate the model behaves exactly as it did before pinning.
 */

import { describe, expect, it, vi } from 'vitest'

vi.mock('./data', async () => {
  const { atom } = await import('nanostores')

  return {
    $botMeta: atom({}),
    saveBotMeta: vi.fn(async () => ({ serverOutcome: 'persisted', serverPersisted: true }))
  }
})

vi.mock('./routing', () => ({
  botRosterMeta: (bot: { name: string }, meta: Record<string, unknown>) => meta[bot.name]
}))

vi.mock('./shared', () => ({ getPluginCtx: () => ({ storage: { get: (_key: string, fallback: unknown) => fallback, set: () => {} } }) }))

import type { RosterRow } from './types'
import {
  groupRowsBySection,
  PINNED_SECTION_ID,
  PINNED_SECTION_KEY,
  sectionOrderClass,
  UNASSIGNED_SECTION_KEY
} from './user-sections'

type Meta = Record<string, { pinned?: boolean; sectionId?: null | string; sectionName?: string }>

const bot = (name: string) => ({ name }) as RosterRow
const row = (name: string) => ({ bot: bot(name), kind: 'bot' as const })
const groupRow = (name: string) => ({ kind: 'group' as const, name })
const pinnedBy = (meta: Meta) => (entry: { bot?: RosterRow }) => Boolean(entry.bot && meta[entry.bot.name]?.pinned)
const names = (block: { rows: { bot?: RosterRow; name?: string }[] }) =>
  block.rows.map(entry => entry.bot?.name ?? entry.name)

describe('user sections — pinned band', () => {
  const sections = [
    { id: 'repo-a', name: 'Repo A' },
    { id: 'sec-x', name: 'X' },
    { id: 'suite-s', name: 'Suite S' }
  ]
  const meta: Meta = {
    pin1: { pinned: true, sectionId: 'repo-a', sectionName: 'Repo A' },
    pin2: { pinned: true, sectionId: 'sec-x', sectionName: 'X' },
    suite: { sectionId: 'suite-s', sectionName: 'Suite S' },
    repo: { sectionId: 'repo-a', sectionName: 'Repo A' },
    sec: { sectionId: 'sec-x', sectionName: 'X' },
    loose1: {},
    loose2: {},
    loose3: {}
  }
  const rows = [
    row('pin1'),
    row('suite'),
    row('pin2'),
    row('repo'),
    row('sec'),
    row('loose1'),
    row('loose2'),
    row('loose3')
  ]

  it('orders the full roster Pinned → suites → repos → other → Unassigned', () => {
    const blocks = groupRowsBySection(rows, sections, meta, {}, pinnedBy(meta))

    expect(blocks.map(block => block.id)).toEqual([PINNED_SECTION_ID, 'suite-s', 'repo-a', 'sec-x', null])
    expect(blocks[0].key).toBe(PINNED_SECTION_KEY)
    expect(blocks.at(-1)!.key).toBe(UNASSIGNED_SECTION_KEY)
    expect(blocks.map(block => sectionOrderClass(block.id))).toEqual([0, 1, 2, 3, 4])
  })

  it('draws a pinned bot in Pinned and not in the section it came from', () => {
    const blocks = groupRowsBySection(rows, sections, meta, {}, pinnedBy(meta))
    const pinned = blocks.find(block => block.id === PINNED_SECTION_ID)!

    expect(names(pinned)).toEqual(['pin1', 'pin2'])
    expect(names(blocks.find(block => block.id === 'repo-a')!)).toEqual(['repo'])
    expect(names(blocks.find(block => block.id === 'sec-x')!)).toEqual(['sec'])
    // Every row still lands exactly once.
    expect(blocks.flatMap(block => block.rows)).toHaveLength(rows.length)
  })

  it('creates no Pinned block when nothing is pinned', () => {
    const unpinned: Meta = { a: { sectionId: 'repo-a', sectionName: 'Repo A' }, b: {} }
    const blocks = groupRowsBySection([row('a'), row('b')], sections, unpinned, {}, pinnedBy(unpinned))

    expect(blocks.some(block => block.id === PINNED_SECTION_ID)).toBe(false)
  })

  it('puts Pinned first even with no user sections, keeping the rest in their current order', () => {
    const bare: Meta = { p1: { pinned: true }, p2: { pinned: true }, a: {}, b: {} }
    const blocks = groupRowsBySection([row('p1'), row('a'), row('p2'), row('b')], [], bare, {}, pinnedBy(bare))

    expect(blocks.map(block => block.id)).toEqual([PINNED_SECTION_ID, null])
    expect(names(blocks[0])).toEqual(['p1', 'p2'])
    expect(names(blocks[1])).toEqual(['a', 'b'])
  })

  it('preserves the received order inside Pinned (not alphabetical)', () => {
    const ordered: Meta = { zeta: { pinned: true }, alpha: { pinned: true } }
    const blocks = groupRowsBySection([row('zeta'), row('alpha')], [], ordered, {}, pinnedBy(ordered))

    expect(names(blocks[0])).toEqual(['zeta', 'alpha'])
  })

  it('without the predicate keeps the historic order and leaves pinned bots in their sections', () => {
    const legacy: Meta = {
      ...meta,
      suite: { ...meta.suite, pinned: true }
    }
    const blocks = groupRowsBySection(rows, sections, legacy, {})

    expect(blocks.map(block => block.id)).toEqual(['repo-a', 'sec-x', 'suite-s', null])
    expect(names(blocks.find(block => block.id === 'suite-s')!)).toEqual(['suite'])
    expect(blocks.some(block => block.id === PINNED_SECTION_ID)).toBe(false)
  })

  it('omits Pinned when the filtered rows no longer contain the pinned bot', () => {
    const filtered = [row('repo'), row('loose1')]
    const blocks = groupRowsBySection(filtered, sections, meta, {}, pinnedBy(meta))

    expect(blocks.some(block => block.id === PINNED_SECTION_ID)).toBe(false)
  })

  it('never pins a group chat, even when the predicate says so', () => {
    const blocks = groupRowsBySection([groupRow('Team'), row('bot')], [], meta, {}, () => true)
    const pinned = blocks.find(block => block.id === PINNED_SECTION_ID)!

    expect(names(pinned)).toEqual(['bot'])
    expect(names(blocks.find(block => block.id === null)!)).toEqual(['Team'])
  })
})
