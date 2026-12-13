import { describe, expect, it } from 'vitest'

import { blockedAgeLabel, buildOngoing, needsYou, ongoingTone } from './ongoing'
import type { KanbanBoard, KanbanTask } from './types'

const NOW = 1_700_000_000

const task = (over: Partial<KanbanTask> & { id: string }): KanbanTask => ({
  title: over.id,
  status: 'ready',
  ...over
})

/** Group tasks into the board's column shape (what the pane actually reads). */
const board = (tasks: KanbanTask[], links?: Record<string, string[]>): KanbanBoard => {
  const byStatus = new Map<string, KanbanTask[]>()

  for (const t of tasks) {
    byStatus.set(t.status, [...(byStatus.get(t.status) ?? []), t])
  }

  return {
    columns: [...byStatus].map(([name, list]) => ({ name, tasks: list })),
    tenants: [],
    assignees: [],
    latest_event_id: 0,
    now: NOW,
    links
  }
}

describe('buildOngoing', () => {
  it('groups a parent’s children into one front, loose cards aside', () => {
    const p = task({ id: 'p', title: 'Front P' })
    const a = task({ id: 'a', status: 'running' })
    const b = task({ id: 'b', status: 'done' })
    const solo = task({ id: 'solo', title: 'Solo' })

    const model = buildOngoing(board([p, a, b, solo], { p: ['b', 'a'] }), 'alpha')

    expect(model.fronts).toHaveLength(1)
    expect(model.fronts[0]!.parent.id).toBe('p')
    expect(model.fronts[0]!.children.map(c => c.id)).toEqual(['a', 'b'])
    expect(model.fronts[0]!.done).toBe(1)
    expect(model.fronts[0]!.total).toBe(2)
    expect(model.loose.map(t => t.id)).toEqual(['solo'])
  })

  it('orders children running → human-blocked → dependency → done', () => {
    const p = task({ id: 'p' })
    const running = task({ id: 'running', status: 'running' })
    const needs = task({ id: 'needs', status: 'blocked', block_kind: 'needs_input' })
    const dep = task({ id: 'dep', status: 'blocked', block_kind: 'dependency' })
    const done = task({ id: 'done', status: 'done' })

    const model = buildOngoing(board([p, done, dep, needs, running], { p: ['done', 'dep', 'needs', 'running'] }), '')

    expect(model.fronts[0]!.children.map(c => c.id)).toEqual(['running', 'needs', 'dep', 'done'])
  })

  it('counts only human-blocked children this profile owns, and flags the front', () => {
    const p = task({ id: 'p' })
    const mine = task({ id: 'mine', status: 'blocked', block_kind: 'needs_input', assignee: 'alpha' })
    const theirs = task({ id: 'theirs', status: 'blocked', block_kind: 'needs_input', assignee: 'beta' })
    const unowned = task({ id: 'unowned', status: 'blocked', block_kind: 'capability' })
    const dep = task({ id: 'dep', status: 'blocked', block_kind: 'dependency' })

    const model = buildOngoing(
      board([p, mine, theirs, unowned, dep], { p: ['mine', 'theirs', 'unowned', 'dep'] }),
      'alpha'
    )

    // mine + unowned are the human waits this profile sees; theirs is another
    // profile's, dep is waiting on work — neither counts.
    expect(model.fronts[0]!.waiting).toBe(2)
    expect(model.waitingFronts).toBe(1)
  })

  it('sorts waiting fronts first and complete fronts last', () => {
    const p1 = task({ id: 'p1', title: 'Waiting' })
    const p2 = task({ id: 'p2', title: 'Active' })
    const p3 = task({ id: 'p3', title: 'Complete' })

    const model = buildOngoing(
      board(
        [
          p1,
          task({ id: 'w', status: 'blocked', block_kind: 'needs_input' }),
          p2,
          task({ id: 'r', status: 'running' }),
          p3,
          task({ id: 'd', status: 'done' })
        ],
        { p1: ['w'], p2: ['r'], p3: ['d'] }
      ),
      ''
    )

    expect(model.fronts.map(f => f.parent.id)).toEqual(['p1', 'p2', 'p3'])
    expect(model.fronts[2]!.complete).toBe(true)
  })

  it('treats every card as loose on a backend without links', () => {
    const tasks = [task({ id: 'a' }), task({ id: 'b', status: 'running' })]

    const model = buildOngoing(board(tasks), '')

    expect(model.fronts).toHaveLength(0)
    expect(model.loose.map(t => t.id)).toEqual(['b', 'a'])
    expect(model.waitingFronts).toBe(0)
  })
})

describe('needsYou / ongoingTone', () => {
  it('separates human waits from dependency waits', () => {
    expect(needsYou(task({ id: 'x', status: 'blocked', block_kind: 'needs_input' }))).toBe(true)
    expect(needsYou(task({ id: 'x', status: 'blocked', block_kind: 'capability' }))).toBe(true)
    expect(needsYou(task({ id: 'x', status: 'blocked', block_kind: null }))).toBe(true)
    expect(needsYou(task({ id: 'x', status: 'blocked', block_kind: 'dependency' }))).toBe(false)
    expect(needsYou(task({ id: 'x', status: 'running' }))).toBe(false)
  })

  it('maps status and block kind to a tone', () => {
    expect(ongoingTone(task({ id: 'x', status: 'running' }))).toBe('running')
    expect(ongoingTone(task({ id: 'x', status: 'review' }))).toBe('running')
    expect(ongoingTone(task({ id: 'x', status: 'done' }))).toBe('done')
    expect(ongoingTone(task({ id: 'x', status: 'blocked', block_kind: 'needs_input' }))).toBe('needs')
    expect(ongoingTone(task({ id: 'x', status: 'blocked', block_kind: 'dependency' }))).toBe('dependency')
    expect(ongoingTone(task({ id: 'x', status: 'blocked', block_kind: 'transient' }))).toBe('stuck')
    expect(ongoingTone(task({ id: 'x', status: 'ready' }))).toBe('queue')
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
