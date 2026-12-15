import { describe, expect, it } from 'vitest'

import type { OngoingPayload, OngoingRow } from './api'
import { blockedAgeLabel, buildBotOngoing, needsYou, ongoingTone } from './ongoing'

const NOW = 1_700_000_000

const row = (over: Partial<OngoingRow> & { id: string }): OngoingRow => ({
  title: over.id,
  status: 'ready',
  board: 'default',
  board_name: 'Default',
  ...over
})

const payload = (
  groups: Partial<OngoingPayload['groups']>,
  over: Partial<OngoingPayload> = {}
): OngoingPayload => ({
  now: NOW,
  assignee: 'bee-dev',
  boards: [{ slug: 'default', name: 'Default' }],
  groups: { blocked: [], queue: [], running: [], ...groups },
  counts: { blocked: 0, queue: 0, running: 0, waiting: 0 },
  ...over
})

describe('buildBotOngoing', () => {
  it('orders running before review and the oldest first', () => {
    const model = buildBotOngoing(
      payload({
        running: [
          row({ id: 'rev', status: 'review', created_at: 100 }),
          row({ id: 'run-new', status: 'running', created_at: 300 }),
          row({ id: 'run-old', status: 'running', created_at: 100 })
        ]
      })
    )

    expect(model.running.map(t => t.id)).toEqual(['run-old', 'run-new', 'rev'])
  })

  it('orders blocked: human decision, then a generic stall, dependency last — oldest first', () => {
    const model = buildBotOngoing(
      payload({
        blocked: [
          row({ id: 'dep', status: 'blocked', block_kind: 'dependency', created_at: 10 }),
          row({ id: 'stall', status: 'blocked', block_kind: null, created_at: 50 }),
          row({ id: 'needs', status: 'blocked', block_kind: 'needs_input', created_at: 200 }),
          row({ id: 'cap', status: 'blocked', block_kind: 'capability', created_at: 100 })
        ]
      })
    )

    expect(model.blocked.map(t => t.id)).toEqual(['cap', 'needs', 'stall', 'dep'])
  })

  it('keeps the queue in the backend dispatch order (priority DESC, created_at ASC)', () => {
    const model = buildBotOngoing(
      payload({
        queue: [
          row({ id: 'p9', status: 'ready', priority: 9 }),
          row({ id: 'p5', status: 'todo', priority: 5 }),
          row({ id: 'p1', status: 'triage', priority: 1 })
        ]
      })
    )

    expect(model.queue.map(t => t.id)).toEqual(['p9', 'p5', 'p1'])
  })

  it('counts waiting only for human blocks and totals every live row', () => {
    const model = buildBotOngoing(
      payload({
        running: [row({ id: 'r', status: 'running' })],
        blocked: [
          row({ id: 'needs', status: 'blocked', block_kind: 'needs_input' }),
          row({ id: 'stall', status: 'blocked', block_kind: null }),
          row({ id: 'dep', status: 'blocked', block_kind: 'dependency' })
        ],
        queue: [row({ id: 'q', status: 'todo' })]
      })
    )

    expect(model.counts).toEqual({ blocked: 3, queue: 1, running: 1, waiting: 2 })
    expect(model.total).toBe(5)
  })

  it('is empty for a missing payload', () => {
    const model = buildBotOngoing(null)

    expect(model.total).toBe(0)
    expect(model.boards).toEqual([])
    expect(model.running).toEqual([])
    expect(model.blocked).toEqual([])
    expect(model.queue).toEqual([])
  })
})

describe('needsYou / ongoingTone', () => {
  it('separates human waits from dependency waits', () => {
    expect(needsYou(row({ id: 'x', status: 'blocked', block_kind: 'needs_input' }))).toBe(true)
    expect(needsYou(row({ id: 'x', status: 'blocked', block_kind: 'capability' }))).toBe(true)
    expect(needsYou(row({ id: 'x', status: 'blocked', block_kind: null }))).toBe(true)
    expect(needsYou(row({ id: 'x', status: 'blocked', block_kind: 'dependency' }))).toBe(false)
    expect(needsYou(row({ id: 'x', status: 'running' }))).toBe(false)
  })

  it('maps status and block kind to a tone', () => {
    expect(ongoingTone(row({ id: 'x', status: 'running' }))).toBe('running')
    expect(ongoingTone(row({ id: 'x', status: 'review' }))).toBe('running')
    expect(ongoingTone(row({ id: 'x', status: 'done' }))).toBe('done')
    expect(ongoingTone(row({ id: 'x', status: 'blocked', block_kind: 'needs_input' }))).toBe('needs')
    expect(ongoingTone(row({ id: 'x', status: 'blocked', block_kind: 'dependency' }))).toBe('dependency')
    expect(ongoingTone(row({ id: 'x', status: 'blocked', block_kind: 'transient' }))).toBe('stuck')
    expect(ongoingTone(row({ id: 'x', status: 'ready' }))).toBe('queue')
  })
})

describe('blockedAgeLabel', () => {
  it('stays in elapsed units, never a calendar word', () => {
    expect(blockedAgeLabel(NOW - 14 * 60, NOW)).toBe('14 min')
    expect(blockedAgeLabel(NOW - (7 * 3600 + 14 * 60), NOW)).toBe('7 h 14')
    expect(blockedAgeLabel(NOW - (2 * 86400 + 3 * 3600), NOW)).toBe('2 d 3 h')
    expect(blockedAgeLabel(null, NOW)).toBe('')
    expect(blockedAgeLabel(undefined, NOW)).toBe('')
  })
})
