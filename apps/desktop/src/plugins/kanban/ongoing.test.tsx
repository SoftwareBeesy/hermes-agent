import type * as HermesSdk from '@hermes/plugin-sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { OngoingPayload, OngoingRow } from './api'
import { en } from './i18n'
import type * as KanbanI18n from './i18n'
import { blockedAgeLabel, buildBotOngoing, needsYou, OngoingPane, ongoingTone, subjectOfTitle } from './ongoing'

const NOW = 1_700_000_000

const mocks = vi.hoisted(() => ({
  fetchOngoing: vi.fn(),
  focusedProfile: null as null | {
    get: () => string
    listen: (listener: () => void) => () => void
    set: (value: string) => void
  },
  focusedSession: null as null | {
    get: () => null | string
    listen: (listener: () => void) => () => void
    set: (value: null | string) => void
  }
}))

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const original = await importOriginal<typeof HermesSdk>()
  const { atom } = await import('nanostores')
  const focusedProfile = atom('')
  const focusedSession = atom<null | string>(null)

  mocks.focusedProfile = focusedProfile
  mocks.focusedSession = focusedSession

  return {
    ...original,
    host: {
      ...original.host,
      state: { ...original.host.state, focusedSessionId: focusedSession, focusedSessionProfile: focusedProfile }
    }
  }
})

// The pane's render tree is exercised below; the REST door and the shared UI
// bundle are the only boundaries mocked away.
vi.mock('./api', async () => {
  const { atom } = await import('nanostores')

  return {
    $pendingOpenTask: atom(null),
    fetchOngoing: mocks.fetchOngoing,
    ongoingKey: (scope: string, profile: string, sessionId?: null | string) => [
      'kanban',
      'ongoing',
      scope,
      profile,
      sessionId || 'all'
    ],
    useKanbanScope: () => 'local'
  }
})
vi.mock('./ui', async () => {
  const { en } = await vi.importActual<typeof KanbanI18n>('./i18n')

  return { useKanban: () => en }
})

const row = (over: Partial<OngoingRow> & { id: string }): OngoingRow => ({
  title: over.id,
  status: 'ready',
  board: 'default',
  board_name: 'Default',
  ...over
})

const payload = (groups: Partial<OngoingPayload['groups']>, over: Partial<OngoingPayload> = {}): OngoingPayload => ({
  now: NOW,
  assignee: 'bee-dev',
  boards: [{ slug: 'default', name: 'Default' }],
  groups: { blocked: [], done: [], queue: [], running: [], ...groups },
  counts: { blocked: 0, delegated: 0, done: 0, queue: 0, running: 0, waiting: 0, waiting_operator: 0, waiting_work: 0 },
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

  it('orders blocked: operator waits first, then other work — oldest block first', () => {
    const model = buildBotOngoing(
      payload({
        blocked: [
          row({ id: 'dep', status: 'blocked', block_kind: 'dependency', while_waiting: 'work', created_at: 10 }),
          row({ id: 'stall', status: 'blocked', block_kind: null, while_waiting: 'unknown', created_at: 50 }),
          row({
            id: 'needs',
            status: 'blocked',
            block_kind: 'needs_input',
            while_waiting: 'operator',
            created_at: 200
          }),
          row({ id: 'cap', status: 'blocked', block_kind: 'capability', while_waiting: 'operator', created_at: 100 })
        ]
      })
    )

    expect(model.blocked.map(t => t.id)).toEqual(['cap', 'needs', 'dep', 'stall'])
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

  it('counts operator and work waits from the server classification', () => {
    const model = buildBotOngoing(
      payload({
        running: [row({ id: 'r', status: 'running' })],
        blocked: [
          row({ id: 'needs', status: 'blocked', block_kind: 'needs_input', while_waiting: 'operator' }),
          row({ id: 'stall', status: 'blocked', block_kind: null, while_waiting: 'unknown' }),
          row({ id: 'dep', status: 'blocked', block_kind: 'dependency', while_waiting: 'work' })
        ],
        queue: [row({ id: 'q', status: 'todo' })]
      })
    )

    expect(model.counts).toEqual({
      blocked: 3,
      delegated: 0,
      done: 0,
      no_conversation: 0,
      queue: 1,
      running: 1,
      waiting: 2,
      waiting_operator: 1,
      waiting_work: 2
    })
    expect(model.counts.waiting_operator + model.counts.waiting_work).toBe(model.blocked.length)
    expect(model.total).toBe(5)
  })

  it('orders done newest completion first and folds it into the total', () => {
    const model = buildBotOngoing(
      payload({
        done: [
          row({ id: 'd-old', status: 'done', completed_at: NOW - 20 * 3600 }),
          row({ id: 'd-new', status: 'done', completed_at: NOW - 3600 })
        ]
      })
    )

    expect(model.done.map(t => t.id)).toEqual(['d-new', 'd-old'])
    expect(model.counts.done).toBe(2)
    expect(model.total).toBe(2)
  })

  it('keeps the live "with others" count out of recent done history', () => {
    const model = buildBotOngoing(
      payload({
        queue: [row({ id: 'q', status: 'todo', origin: 'delegated', owner: 'jarvis' })],
        done: [row({ id: 'd', status: 'done', origin: 'delegated', owner: 'jarvis', completed_at: NOW - 60 })]
      })
    )

    expect(model.counts.delegated).toBe(1)
  })

  it('counts delegated rows from origin across every group', () => {
    const model = buildBotOngoing(
      payload({
        running: [row({ id: 'own', status: 'running', origin: 'own' })],
        blocked: [
          row({ id: 'deleg', status: 'blocked', block_kind: 'needs_input', origin: 'delegated', owner: 'jarvis' })
        ],
        queue: [
          row({ id: 'legacy', status: 'ready' }),
          row({ id: 'q', status: 'todo', origin: 'delegated', owner: null })
        ]
      })
    )

    expect(model.counts.delegated).toBe(2)
    expect(model.total).toBe(4)
  })

  it('is empty for a missing payload', () => {
    const model = buildBotOngoing(null)

    expect(model.total).toBe(0)
    expect(model.boards).toEqual([])
    expect(model.running).toEqual([])
    expect(model.blocked).toEqual([])
    expect(model.queue).toEqual([])
  })

  it('scopes the subject groups to the focused conversation and splits legacy cards', () => {
    const model = buildBotOngoing(
      payload({
        running: [
          row({ id: 'mine', title: 'Mine', status: 'running', session_id: 'S' }),
          row({ id: 'theirs', title: 'Theirs', status: 'running', session_id: 'T' }),
          row({ id: 'legacy', title: 'Legacy', status: 'running' })
        ]
      }),
      'S'
    )

    expect(model.running.map(item => item.id)).toEqual(['mine'])
    expect(model.noConversation.map(item => item.id)).toEqual(['legacy'])
    expect(model.counts.no_conversation).toBe(1)
    expect(model.total).toBe(2)
  })

  it('keeps every row and no legacy block when no conversation is focused', () => {
    const model = buildBotOngoing(
      payload({
        running: [
          row({ id: 'mine', status: 'running', session_id: 'S' }),
          row({ id: 'theirs', status: 'running', session_id: 'T' }),
          row({ id: 'legacy', status: 'running' })
        ]
      })
    )

    expect(model.running.map(item => item.id).sort()).toEqual(['legacy', 'mine', 'theirs'])
    expect(model.noConversation).toEqual([])
    expect(model.counts.no_conversation).toBe(0)
    expect(model.total).toBe(3)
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
    expect(blockedAgeLabel(NOW - 3 * 3600, NOW)).toBe('3 h')
    expect(blockedAgeLabel(null, NOW)).toBe('')
    expect(blockedAgeLabel(undefined, NOW)).toBe('')
  })
})

describe('the Em andamento row age', () => {
  beforeEach(() => {
    mocks.fetchOngoing.mockReset()
    mocks.focusedProfile?.set('')
    mocks.focusedSession?.set(null)
  })

  afterEach(() => {
    cleanup()
  })

  function renderPane(data: OngoingPayload, sessionId: null | string = null) {
    mocks.fetchOngoing.mockResolvedValue(data)
    mocks.focusedProfile!.set('bee-dev')
    mocks.focusedSession!.set(sessionId)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })

    return render(
      <QueryClientProvider client={client}>
        <OngoingPane />
      </QueryClientProvider>
    )
  }

  it('shows a running row’s age from created_at', async () => {
    renderPane(
      payload({
        running: [row({ id: 'r1', title: 'Running work', status: 'running', created_at: NOW - (2 * 3600 + 10 * 60) })]
      })
    )

    expect(await screen.findByText('for 2 h 10')).toBeTruthy()
  })

  it('shows a queued row’s age from created_at', async () => {
    renderPane(
      payload({
        queue: [row({ id: 'q1', title: 'Scheduled work', status: 'scheduled', created_at: NOW - 14 * 60 })]
      })
    )

    expect(await screen.findByText('for 14 min')).toBeTruthy()
  })

  it('ages a blocked row from blocked_at, never created_at', async () => {
    renderPane(
      payload({
        blocked: [
          row({
            id: 'b1',
            title: 'Blocked work',
            status: 'blocked',
            block_kind: 'needs_input',
            created_at: NOW - 3 * 86400,
            blocked_at: NOW - 14 * 60
          })
        ]
      })
    )

    expect(await screen.findByText('for 14 min')).toBeTruthy()
    expect(screen.queryByText('for 3 d 0 h')).toBeNull()
  })

  it('renders the waiting banner without any icon', async () => {
    renderPane(
      payload({
        blocked: [
          row({ id: 'b1', title: 'Needs you', status: 'blocked', block_kind: 'needs_input', blocked_at: NOW - 60 })
        ]
      })
    )

    const banner = await screen.findByTestId('ongoing-waiting-banner')

    expect(banner.textContent).toContain(en.ongoing.waiting(1))
    expect(banner.querySelector('svg, .codicon')).toBeNull()
  })

  it('labels a delegated card with its owner and rolls the header count', async () => {
    renderPane(
      payload({
        queue: [
          row({ id: 'd1', title: 'Delegated work', status: 'todo', origin: 'delegated', owner: 'jarvis' }),
          row({ id: 'own1', title: 'Own work', status: 'ready', origin: 'own', owner: 'bee-dev' })
        ]
      })
    )

    expect(await screen.findByText(en.ongoing.delegatedTo('jarvis'))).toBeTruthy()
    expect(screen.queryByText(en.ongoing.delegatedTo('bee-dev'))).toBeNull()
    expect(screen.getByTestId('ongoing-summary').textContent).toBe(en.ongoing.summary(0, 0, 2, 0, 1))
  })

  it('labels a delegated card with no owner', async () => {
    renderPane(
      payload({
        queue: [row({ id: 'd2', title: 'Nobody owns it', status: 'ready', origin: 'delegated', owner: null })]
      })
    )

    expect(await screen.findByText(en.ongoing.delegatedTo(null))).toBeTruthy()
  })

  it('renders running, the two stopped subsections, queue and done with all counts', async () => {
    renderPane(
      payload({
        running: [row({ id: 'r', title: 'Running work', status: 'running' })],
        blocked: [
          row({
            id: 'b',
            title: 'Blocked work',
            status: 'blocked',
            block_kind: 'transient',
            while_waiting: 'unknown',
            blocked_at: NOW - 60
          })
        ],
        queue: [row({ id: 'q', title: 'Queued work', status: 'todo' })],
        done: [row({ id: 'd', title: 'Ready work', status: 'done', completed_at: NOW - 60 })]
      })
    )

    expect(await screen.findByText(en.ongoing.groupRunning)).toBeTruthy()
    expect(screen.getByText(en.ongoing.groupWaitingWork)).toBeTruthy()
    expect(screen.queryByText(en.ongoing.groupWaitingYou)).toBeNull()
    expect(screen.getByText(en.ongoing.groupQueue)).toBeTruthy()
    expect(screen.getByText(en.ongoing.groupDone)).toBeTruthy()
    expect(screen.getByText('Ready work')).toBeTruthy()
    expect(screen.getByTestId('ongoing-summary').textContent).toBe(en.ongoing.summary(1, 1, 1, 1, 0))
  })

  it('splits stopped cards into waits on you vs waits on other work', async () => {
    renderPane(
      payload({
        blocked: [
          row({
            id: 'op',
            title: 'Needs your OK',
            status: 'blocked',
            block_kind: 'needs_input',
            while_waiting: 'operator',
            blocked_at: NOW - 3 * 3600
          }),
          row({
            id: 'wk',
            title: 'Waiting on a parent',
            status: 'blocked',
            block_kind: 'dependency',
            while_waiting: 'work',
            blocked_at: NOW - 3600
          })
        ]
      })
    )

    expect(await screen.findByText('Needs your OK')).toBeTruthy()
    expect(screen.getByText(en.ongoing.groupWaitingYou)).toBeTruthy()
    expect(screen.getByText(en.ongoing.groupWaitingWork)).toBeTruthy()
    // Each subsection carries its own count, and the header's "Blocked" is their sum.
    expect(screen.getByText('Waiting on a parent')).toBeTruthy()
    expect(screen.getByTestId('ongoing-summary').textContent).toBe(en.ongoing.summary(0, 2, 0, 0, 0))
  })

  it('shows the written block reason when the event carried one', async () => {
    renderPane(
      payload({
        blocked: [
          row({
            id: 'b1',
            title: 'Deploy',
            status: 'blocked',
            block_kind: 'needs_input',
            while_waiting: 'operator',
            block_reason: 'preciso do OK do Carlos para o deploy',
            block_reason_at: NOW - 3600
          })
        ]
      })
    )

    expect(await screen.findByText('preciso do OK do Carlos para o deploy')).toBeTruthy()
  })

  it('says the reason was not recorded instead of inventing one', async () => {
    renderPane(
      payload({
        blocked: [
          row({
            id: 'b1',
            title: 'Deploy',
            status: 'blocked',
            block_kind: 'needs_input',
            while_waiting: 'operator',
            block_reason: null,
            block_reason_at: NOW - 3600
          })
        ]
      })
    )

    expect(await screen.findByText(en.ongoing.noBlockReason)).toBeTruthy()
  })

  it('keeps the block age on every stopped line (3 h here)', async () => {
    renderPane(
      payload({
        blocked: [
          row({
            id: 'b1',
            title: 'Deploy',
            status: 'blocked',
            block_kind: 'needs_input',
            while_waiting: 'operator',
            blocked_at: NOW - 3 * 3600
          })
        ]
      })
    )

    expect(await screen.findByText(en.ongoing.age('3 h'))).toBeTruthy()
  })

  it('never prints the raw task id on a line (D-065)', async () => {
    renderPane(
      payload({
        blocked: [
          row({
            id: 't_deadbeef',
            title: 'Deploy',
            status: 'blocked',
            block_kind: 'needs_input',
            while_waiting: 'operator',
            blocked_at: NOW - 60
          })
        ]
      })
    )

    expect(await screen.findByText('Deploy')).toBeTruthy()
    expect(screen.queryByText('t_deadbeef')).toBeNull()
  })
})

describe('the Em andamento conversation scope', () => {
  beforeEach(() => {
    mocks.fetchOngoing.mockReset()
    mocks.focusedProfile?.set('')
    mocks.focusedSession?.set(null)
  })

  afterEach(() => {
    cleanup()
  })

  it('shows only the focused conversation, moves legacy cards apart, and re-reads on focus move', async () => {
    const bySession: Record<string, OngoingPayload> = {
      S: payload({
        running: [
          row({ id: 'mine', title: 'Mine', status: 'running', session_id: 'S' }),
          row({ id: 'theirs', title: 'Theirs', status: 'running', session_id: 'T' }),
          row({ id: 'legacy', title: 'Legacy', status: 'running' })
        ]
      }),
      T: payload({
        running: [
          row({ id: 'theirs', title: 'Theirs', status: 'running', session_id: 'T' }),
          row({ id: 'other', title: 'Other', status: 'running', session_id: 'Z' })
        ]
      })
    }

    mocks.fetchOngoing.mockImplementation(async (_assignee: string, sessionId?: null | string) => {
      return bySession[sessionId ?? '']
    })
    mocks.focusedProfile!.set('bee-dev')
    mocks.focusedSession!.set('S')
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })

    render(
      <QueryClientProvider client={client}>
        <OngoingPane />
      </QueryClientProvider>
    )

    expect(await screen.findByText('Mine')).toBeTruthy()
    expect(mocks.fetchOngoing).toHaveBeenLastCalledWith('bee-dev', 'S')
    expect(screen.queryByText('Theirs')).toBeNull()
    expect(screen.queryByText('Other')).toBeNull()
    expect(screen.getByTestId('ongoing-no-conversation').textContent).toContain('Legacy')
    expect(screen.getByTestId('ongoing-summary').textContent).toBe(en.ongoing.summary(1, 0, 0, 0, 0, 1))

    act(() => {
      mocks.focusedSession!.set('T')
    })

    expect(await screen.findByText('Theirs')).toBeTruthy()
    expect(mocks.fetchOngoing).toHaveBeenLastCalledWith('bee-dev', 'T')
    expect(screen.queryByText('Mine')).toBeNull()
    expect(screen.queryByText('Legacy')).toBeNull()
    expect(screen.queryByText('Other')).toBeNull()
    expect(screen.queryByTestId('ongoing-no-conversation')).toBeNull()
    expect(screen.getByTestId('ongoing-summary').textContent).toBe(en.ongoing.summary(1, 0, 0, 0, 0, 0))
  })
})

describe('subjectOfTitle', () => {
  it('takes the first bracketed prefix only, stripped and capped', () => {
    expect(subjectOfTitle('[kit] deploy the panel')).toBe('kit')
    expect(subjectOfTitle('[  runbook  ] roll back')).toBe('runbook')
    expect(subjectOfTitle('[one] then [two]')).toBe('one')
    expect(subjectOfTitle(`[${'x'.repeat(60)}] long`)).toBe('x'.repeat(40))
    expect(subjectOfTitle('[] nothing')).toBeNull()
    expect(subjectOfTitle('[   ] blanks')).toBeNull()
    expect(subjectOfTitle('[unclosed')).toBeNull()
    expect(subjectOfTitle('plain title')).toBeNull()
  })
})

describe('buildBotOngoing subjects', () => {
  it('orders subjects by live total, then name, with no-subject last', () => {
    const model = buildBotOngoing(
      payload({
        running: [
          row({ id: 'a1', title: '[alpha] a1', status: 'running' }),
          row({ id: 'n1', title: 'loose one', status: 'running' }),
          row({ id: 'n2', title: 'loose two', status: 'running' })
        ],
        blocked: [
          row({
            id: 'a2',
            title: '[alpha] a2',
            status: 'blocked',
            block_kind: 'needs_input',
            while_waiting: 'operator'
          })
        ],
        queue: [row({ id: 'b1', title: '[beta] b1', status: 'todo' })]
      })
    )

    // "Sem assunto" has the most live rows but always renders last.
    expect(model.subjects.map(subject => subject.subject)).toEqual(['alpha', 'beta', null])
    expect(model.subjects[0].counts).toEqual({ running: 1, blocked: 1, queue: 0, done: 0 })
  })

  it('honours the payload subject order and still groups every row', () => {
    const model = buildBotOngoing(
      payload(
        {
          running: [row({ id: 'a1', title: '[alpha] a1', status: 'running' })],
          queue: [row({ id: 'b1', title: '[beta] b1', status: 'todo' })]
        },
        {
          subjects: [
            { subject: 'beta', counts: { running: 0, blocked: 0, queue: 1, done: 0 } },
            { subject: 'alpha', counts: { running: 1, blocked: 0, queue: 0, done: 0 } }
          ]
        }
      )
    )

    expect(model.subjects.map(subject => subject.subject)).toEqual(['beta', 'alpha'])
    expect(model.subjects[0].queue.map(row => row.id)).toEqual(['b1'])
    expect(model.subjects[1].running.map(row => row.id)).toEqual(['a1'])
  })

  it('keeps an undeclared row’s subject instead of dropping it', () => {
    const model = buildBotOngoing(
      payload(
        {
          running: [row({ id: 'a1', title: '[alpha] a1', status: 'running' })],
          queue: [row({ id: 'g1', title: '[ghost] g1', status: 'todo' })]
        },
        { subjects: [{ subject: 'alpha', counts: { running: 1, blocked: 0, queue: 0, done: 0 } }] }
      )
    )

    expect(model.subjects.map(subject => subject.subject)).toEqual(['alpha', 'ghost'])
  })
})

describe('the Em andamento subject pane', () => {
  beforeEach(() => {
    mocks.fetchOngoing.mockReset()
    mocks.focusedProfile?.set('')
    mocks.focusedSession?.set(null)
  })

  afterEach(() => {
    cleanup()
  })

  function renderPane(data: OngoingPayload, sessionId: null | string = null) {
    mocks.fetchOngoing.mockResolvedValue(data)
    mocks.focusedProfile!.set('bee-dev')
    mocks.focusedSession!.set(sessionId)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })

    return render(
      <QueryClientProvider client={client}>
        <OngoingPane />
      </QueryClientProvider>
    )
  }

  it('renders one header per subject, in order, with "Sem assunto" last', async () => {
    renderPane(
      payload({
        running: [
          row({ id: 'a1', title: '[alpha] a1', status: 'running' }),
          row({ id: 'loose', title: 'loose work', status: 'running' })
        ],
        queue: [row({ id: 'b1', title: '[beta] b1', status: 'todo' })]
      })
    )

    await screen.findByText('loose work')
    const headers = screen.getAllByTestId('ongoing-subject')

    expect(headers.map(header => header.getAttribute('data-subject'))).toEqual(['alpha', 'beta', ''])
    expect(screen.getByText(en.ongoing.noSubject)).toBeTruthy()
    expect(headers[0].textContent).toContain(en.ongoing.subjectCounts(1, 0, 0, 0))
  })

  it('caps a subject at 50 rows and says how many it hid', async () => {
    const running = Array.from({ length: 55 }, (_, index) =>
      row({ id: `r${index}`, title: `[big] row ${index}`, status: 'running' })
    )

    renderPane(payload({ running }))

    const header = await screen.findByTestId('ongoing-subject')

    expect(header.querySelectorAll('li')).toHaveLength(50)
    expect(screen.getByText(en.ongoing.more(5))).toBeTruthy()
    // The header still reports the true, uncapped count.
    expect(screen.getByText(en.ongoing.subjectCounts(55, 0, 0, 0))).toBeTruthy()
  })
})
