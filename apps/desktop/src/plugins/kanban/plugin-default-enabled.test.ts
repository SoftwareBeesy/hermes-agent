// @vitest-environment jsdom
/**
 * PAINELCONV6b: the Kanban plugin ships ON because Bot Mode's "Em andamento"
 * pane rides it — but a stored `kanban=false` is the user's explicit choice and
 * must keep winning over the new default. Resolution goes through the real
 * store (`pluginActive`), never a re-implementation.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest'

import { $pluginDecisions, pluginActive } from '../../contrib/plugins-store'

import plugin from './plugin'

const DECISIONS_KEY = 'hermes.desktop.pluginDecisions.v2'

beforeEach(() => {
  window.localStorage.clear()
  $pluginDecisions.set({})
})

describe('kanban default enablement', () => {
  it('activates a fresh profile with no stored decision', () => {
    expect(plugin.id).toBe('kanban')
    expect(plugin.defaultEnabled).toBe(true)
    expect(pluginActive(plugin.id, plugin.defaultEnabled ?? true)).toBe(true)
  })

  it('stays off when the user persisted kanban=false, despite the on default', async () => {
    window.localStorage.setItem(DECISIONS_KEY, JSON.stringify({ kanban: false }))
    vi.resetModules()

    const store = await import('../../contrib/plugins-store')
    const shipped = (await import('./plugin')).default

    // The persisted choice is what the store loaded, not a default we supplied.
    expect(store.$pluginDecisions.get().kanban).toBe(false)
    expect(store.pluginActive(shipped.id, shipped.defaultEnabled ?? true)).toBe(false)
  })
})
