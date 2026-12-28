/**
 * The "Em andamento" pane's registration contract, asserted by running the real
 * kanban `register()` against a recording plugin context:
 *
 *  - the tab only exists while the Bots pane is on screen (the same
 *    `host.paneVisibility('hermes-bots:pane')` signal hermes-bots keys on), and
 *    is registered/unregistered through the contribution disposer;
 *  - it rides the Scheduled jobs tab strip (`dock: { pane:
 *    'hermes-bots:routines', pos: 'center', enforce: true }`), never a fresh
 *    right-edge column;
 *  - entering Bot Mode drops a remembered Close AND fronts the tab once, on
 *    entry only;
 *  - a desktop without `paneVisibility` keeps the pane always on, docked to the
 *    workspace's right edge (narrow, documented fallback);
 *  - disabling the plugin stops the visibility listener.
 */

import type * as HermesSdk from '@hermes/plugin-sdk'
import type { PluginContext } from '@hermes/plugin-sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { atom } from 'nanostores'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { OngoingPayload, OngoingRow } from './api'
import type * as KanbanI18n from './i18n'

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
  },
  navigate: vi.fn(),
  paneVisibility: vi.fn<(id: string) => unknown>(),
  pendingOpenTask: null as null | {
    get: () => null | { board: string; id: string }
    set: (value: null | { board: string; id: string }) => void
  },
  revealPane: vi.fn(),
  undismissPane: vi.fn()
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
      // A getter so a test can drop the whole capability (older desktop).
      get paneVisibility() {
        return mocks.paneVisibility as typeof original.host.paneVisibility
      },
      navigate: mocks.navigate,
      state: {
        ...original.host.state,
        focusedSessionId: focusedSession,
        focusedSessionProfile: focusedProfile
      },
      revealPane: mocks.revealPane,
      undismissPane: mocks.undismissPane
    }
  }
})

// Boundaries this test does not exercise: the REST door, the board page, and the
// module-level lane atom. The pane's real render tree IS exercised below.
vi.mock('./api', () => {
  const pendingOpenTask = atom<null | { board: string; id: string }>(null)

  mocks.pendingOpenTask = pendingOpenTask

  return {
    $boardSlug: atom(''),
    $pendingOpenTask: pendingOpenTask,
    bindApi: () => () => undefined,
    boardKey: () => ['kanban', 'board'],
    fetchBoard: vi.fn(),
    fetchOngoing: mocks.fetchOngoing,
    ongoingKey: (scope: string, profile: string, sessionId?: null | string, board?: string) =>
      ['kanban', 'ongoing', scope, profile, sessionId || 'all', board ?? 'all'] as const,
    useKanbanScope: () => 'local'
  }
})
vi.mock('./board', () => ({ KanbanBoardPage: () => null }))
vi.mock('./i18n', () => ({ KANBAN_LOCALES: {} }))
vi.mock('./ui', async () => {
  // The real bundle, so assertions can compare against shipped copy.
  const { en } = await vi.importActual<typeof KanbanI18n>('./i18n')

  return { $newTaskLane: atom('triage'), useKanban: () => en }
})

const plugin = (await import('./plugin')).default
const { OngoingPane } = await import('./ongoing')
const { en } = await vi.importActual<typeof KanbanI18n>('./i18n')

interface Registration {
  area: string
  data?: Record<string, unknown>
  id: string
}

/** A recording `PluginContext`: registrations, their disposers, teardown. */
function recordingContext() {
  const disposers: (() => void)[] = []
  const registrations: Registration[] = []
  const unregisters = new Map<string, () => void>()

  const register = (registration: Registration) => {
    registrations.push(registration)

    const unregister = vi.fn(() => {
      registrations.splice(registrations.indexOf(registration), 1)
    })

    unregisters.set(registration.id, unregister)

    return unregister
  }

  const ctx = {
    i18n: {
      register: () => () => undefined,
      onLocaleChange: () => () => undefined,
      t: (key: string) => key
    },
    onDispose: (fn: () => void) => disposers.push(fn),
    register,
    registerMany: (list: Registration[]) => list.forEach(register),
    rest: vi.fn(),
    socket: () => () => undefined,
    storage: { get: async () => undefined, set: async () => undefined }
  }

  return {
    ctx: ctx as unknown as PluginContext,
    dispose: () => disposers.forEach(fn => fn()),
    find: (id: string) => registrations.find(registration => registration.id === id),
    unregisters
  }
}

/** Nanostore stand-ins for the SDK's per-pane visibility stores. */
function paneStores() {
  const stores = new Map<string, ReturnType<typeof atom<boolean>>>()

  mocks.paneVisibility.mockImplementation((id: string) => {
    if (!stores.has(id)) {
      stores.set(id, atom(false))
    }

    return stores.get(id)
  })

  return (id: string) => {
    mocks.paneVisibility(id)

    return stores.get(id)!
  }
}

/** The plugin defers one reconcile to a macrotask so it never re-enters the
 *  tree store mid-mutation. */
const settle = () => new Promise(resolve => setTimeout(resolve, 0))

beforeEach(() => {
  vi.clearAllMocks()
  mocks.paneVisibility = vi.fn<(id: string) => unknown>()
  mocks.focusedProfile!.set('')
  mocks.focusedSession!.set(null)
  mocks.pendingOpenTask!.set(null)
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe('the Em andamento pane', () => {
  it('stays unregistered until the Bots pane is on screen', async () => {
    const store = paneStores()
    const harness = recordingContext()

    plugin.register(harness.ctx)
    await settle()

    expect(harness.find('ongoing')).toBeUndefined()

    store('hermes-bots:pane').set(true)
    await settle()

    const pane = harness.find('ongoing')!

    expect(pane.area).toBe('panes')
    expect(pane.data!.dock).toEqual({ pane: 'hermes-bots:routines', pos: 'center', enforce: true })
    expect(pane.data!.width).toBe('340px')

    harness.dispose()
  })

  it('drops a remembered Close and fronts the tab on entering Bot Mode, once per entry', async () => {
    const store = paneStores()
    const harness = recordingContext()

    plugin.register(harness.ctx)
    store('hermes-bots:pane').set(true)
    await settle()

    expect(mocks.undismissPane).toHaveBeenCalledTimes(1)
    expect(mocks.undismissPane).toHaveBeenCalledWith('kanban:ongoing')
    expect(mocks.revealPane).toHaveBeenCalledTimes(1)
    expect(mocks.revealPane).toHaveBeenCalledWith('kanban:ongoing')

    store('hermes-bots:pane').set(false)
    store('hermes-bots:pane').set(true)
    await settle()

    expect(mocks.undismissPane).toHaveBeenCalledTimes(2)
    expect(mocks.revealPane).toHaveBeenCalledTimes(2)

    harness.dispose()
  })

  it('unregisters when Bot Mode leaves the screen', async () => {
    const store = paneStores()
    const harness = recordingContext()

    store('hermes-bots:pane').set(true)
    plugin.register(harness.ctx)
    await settle()

    expect(harness.find('ongoing')).toBeTruthy()

    store('hermes-bots:pane').set(false)

    expect(harness.unregisters.get('ongoing')).toHaveBeenCalled()
    expect(harness.find('ongoing')).toBeUndefined()

    harness.dispose()
  })

  it('keeps the tab alive while it holds focus', async () => {
    const store = paneStores()
    const harness = recordingContext()

    store('hermes-bots:pane').set(true)
    plugin.register(harness.ctx)
    await settle()

    store('kanban:ongoing').set(true)
    store('hermes-bots:pane').set(false)

    expect(harness.unregisters.get('ongoing')).not.toHaveBeenCalled()
    expect(harness.find('ongoing')).toBeTruthy()

    harness.dispose()
  })

  it('falls back to an always-on right-edge pane without paneVisibility', async () => {
    mocks.paneVisibility = undefined as unknown as typeof mocks.paneVisibility
    const harness = recordingContext()

    plugin.register(harness.ctx)
    await settle()

    const pane = harness.find('ongoing')!

    expect(pane.data!.dock).toEqual({ pane: 'workspace', pos: 'center', enforce: true })
    expect(mocks.undismissPane).toHaveBeenCalledWith('kanban:ongoing')
    expect(mocks.revealPane).toHaveBeenCalledWith('kanban:ongoing')

    harness.dispose()
  })

  it('stops the visibility listener when the plugin is disabled', async () => {
    const store = paneStores()
    const harness = recordingContext()

    plugin.register(harness.ctx)
    await settle()
    harness.dispose()

    store('hermes-bots:pane').set(true)
    await settle()

    expect(harness.find('ongoing')).toBeUndefined()
  })
})

// ── The pane's render tree: follows the focused bot, one readout per bot ─────

const row = (over: Partial<OngoingRow> & { id: string }): OngoingRow => ({
  title: over.id,
  status: 'running',
  board: 'default',
  board_name: 'Default',
  ...over
})

const payload = (assignee: string, groups: Partial<OngoingPayload['groups']>): OngoingPayload => ({
  now: NOW,
  assignee,
  boards: [{ slug: 'default', name: 'Default' }],
  groups: { blocked: [], done: [], queue: [], running: [], ...groups },
  counts: { blocked: 0, delegated: 0, done: 0, queue: 0, running: 0, waiting: 0, waiting_operator: 0, waiting_work: 0 }
})

function renderPane() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  return render(
    <QueryClientProvider client={client}>
      <OngoingPane />
    </QueryClientProvider>
  )
}

describe('the Em andamento pane data', () => {
  it('follows the focused bot from one board to another', async () => {
    mocks.fetchOngoing.mockImplementation(async (assignee: string) =>
      assignee === 'bee-dev'
        ? payload('bee-dev', {
            running: [row({ id: 'a1', title: 'Alpha work', board: 'alpha', board_name: 'Alpha' })]
          })
        : payload('jarvis', {
            queue: [row({ id: 'b1', title: 'Beta work', status: 'todo', board: 'beta', board_name: 'Beta' })]
          })
    )

    mocks.focusedProfile!.set('bee-dev')
    renderPane()

    expect(await screen.findByText('Alpha work')).toBeTruthy()
    expect(mocks.fetchOngoing).toHaveBeenCalledWith('bee-dev', null)

    act(() => mocks.focusedProfile!.set('jarvis'))

    expect(await screen.findByText('Beta work')).toBeTruthy()
    expect(screen.queryByText('Alpha work')).toBeNull()
    expect(mocks.fetchOngoing).toHaveBeenCalledWith('jarvis', null)
  })

  it('asks for a bot when no chat is focused', () => {
    renderPane()

    expect(screen.getAllByText(en.ongoing.pickBot).length).toBeGreaterThan(0)
    expect(mocks.fetchOngoing).not.toHaveBeenCalled()
  })

  it('says nothing is in progress for an empty readout', async () => {
    mocks.fetchOngoing.mockResolvedValue(payload('bee-dev', {}))
    mocks.focusedProfile!.set('bee-dev')
    renderPane()

    expect(await screen.findByText(en.ongoing.empty)).toBeTruthy()
  })

  it('never reports "nothing in progress" when the backend lacks /ongoing', async () => {
    // Old bee.bot backend: the route predates `GET /ongoing`.
    mocks.fetchOngoing.mockRejectedValue(Object.assign(new Error('method not found'), { code: -32601 }))
    mocks.focusedProfile!.set('bee-dev')
    renderPane()

    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(screen.getByText(en.ongoing.unavailable!)).toBeTruthy()
    expect(screen.queryByText(en.ongoing.empty)).toBeNull()
  })

  it('retries the readout from the error state', async () => {
    mocks.fetchOngoing.mockRejectedValue({ code: -32601 })
    mocks.focusedProfile!.set('bee-dev')
    renderPane()

    await screen.findByRole('alert')
    mocks.fetchOngoing.mockResolvedValue(
      payload('bee-dev', {
        running: [row({ id: 'r1', title: 'Back online' })]
      })
    )
    fireEvent.click(screen.getByRole('button', { name: en.ongoing.retry! }))

    expect(await screen.findByText('Back online')).toBeTruthy()
  })

  it('parks the row’s board+id and navigates when a card is clicked', async () => {
    mocks.fetchOngoing.mockResolvedValue(
      payload('bee-dev', {
        running: [row({ id: 't_1', title: 'Pick me', board: 'alpha', board_name: 'Alpha' })]
      })
    )
    mocks.focusedProfile!.set('bee-dev')
    renderPane()

    fireEvent.click(await screen.findByRole('button', { name: /Pick me/ }))

    expect(mocks.pendingOpenTask!.get()).toEqual({ board: 'alpha', id: 't_1' })
    expect(mocks.navigate).toHaveBeenCalledWith('/kanban')
  })
})
