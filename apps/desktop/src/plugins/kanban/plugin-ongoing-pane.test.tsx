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
 *  - entering Bot Mode drops a remembered Close once, on entry only;
 *  - a desktop without `paneVisibility` keeps the pane always on, docked to the
 *    workspace's right edge (narrow, documented fallback);
 *  - disabling the plugin stops the visibility listener.
 */

import type * as HermesSdk from '@hermes/plugin-sdk'
import type { PluginContext } from '@hermes/plugin-sdk'
import { atom } from 'nanostores'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  paneVisibility: vi.fn<(id: string) => unknown>(),
  undismissPane: vi.fn()
}))

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const original = await importOriginal<typeof HermesSdk>()

  return {
    ...original,
    host: {
      ...original.host,
      // A getter so a test can drop the whole capability (older desktop).
      get paneVisibility() {
        return mocks.paneVisibility as typeof original.host.paneVisibility
      },
      undismissPane: mocks.undismissPane
    }
  }
})

// Boundaries this test does not exercise: the REST door, the board page, the
// pane's own render tree, and the module-level lane atom.
vi.mock('./api', () => ({
  $boardSlug: atom(''),
  bindApi: () => () => undefined,
  boardKey: () => ['kanban', 'board'],
  fetchBoard: vi.fn(),
  useKanbanScope: () => 'local'
}))
vi.mock('./board', () => ({ KanbanBoardPage: () => null }))
vi.mock('./i18n', () => ({ KANBAN_LOCALES: {} }))
vi.mock('./ongoing', () => ({ OngoingPane: () => null, OngoingTabTitle: () => null }))
vi.mock('./ui', () => ({ $newTaskLane: atom('triage'), useKanban: () => ({}) }))

const plugin = (await import('./plugin')).default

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
})

afterEach(() => {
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

  it('drops a remembered Close on entering Bot Mode, once per entry', async () => {
    const store = paneStores()
    const harness = recordingContext()

    plugin.register(harness.ctx)
    store('hermes-bots:pane').set(true)
    await settle()

    expect(mocks.undismissPane).toHaveBeenCalledTimes(1)
    expect(mocks.undismissPane).toHaveBeenCalledWith('kanban:ongoing')

    store('hermes-bots:pane').set(false)
    store('hermes-bots:pane').set(true)
    await settle()

    expect(mocks.undismissPane).toHaveBeenCalledTimes(2)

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
