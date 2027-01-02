import type { Unstable_TriggerItem } from '@assistant-ui/core'
import { act, cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { HermesGateway } from '@/hermes'
import { I18nProvider } from '@/i18n'
import { en } from '@/i18n/en'
import { fr } from '@/i18n/fr'
import { queryClient } from '@/lib/query-client'
import { invalidateSlashCompletions } from '@/lib/slash-completion-cache'

import { isSkillItem } from '../composer-utils'

import { useSlashCompletions } from './use-slash-completions'

const CATALOG = {
  categories: [{ name: 'Session', pairs: [['/new', 'Start a new session']] }],
  pairs: [
    ['/new', 'Start a new session'],
    ['/work', 'Kick off a task in a fresh worktree']
  ]
}

// A catalog shaped like a real install: a couple of skills the user lives in,
// a bundled one they have never opened, and one of their own they haven't
// either.
const RANKED_CATALOG = {
  categories: [{ name: 'Session', pairs: [['/new', 'Start a new session']] }],
  pairs: [
    ['/new', 'Start a new session'],
    ['/docx', 'Edit Word documents'],
    ['/research', 'Look it up before answering'],
    ['/research-paper-writing', 'Write an academic paper'],
    ['/work', 'Kick off a task in a fresh worktree']
  ],
  skills: {
    '/docx': { usage: 0, origin: 'local' },
    '/research': { usage: 60, origin: 'local' },
    '/research-paper-writing': { usage: 0, origin: 'bundled' },
    '/work': { usage: 172, origin: 'local' }
  }
}

// A profile that has the four native commands the curated menu relies on.
const MENU_CATALOG = {
  categories: [
    {
      name: 'Session',
      pairs: [
        ['/new', 'Start a new session'],
        ['/btw', 'Ask a side question'],
        ['/stop', 'Stop the active turn'],
        ['/compress', 'Compress context']
      ]
    }
  ],
  pairs: [
    ['/new', 'Start a new session'],
    ['/btw', 'Ask a side question'],
    ['/stop', 'Stop the active turn'],
    ['/compress', 'Compress context']
  ]
}

const CURATED_MENU = [
  ['/premium', 'Premium'],
  ['/deliberar', 'Debate entre modelos'],
  ['/btw', 'Pergunta rápida'],
  ['/stop', 'Para o bot'],
  ['/compress', 'Resume a conversa'],
  ['/new', 'Conversa nova']
]

const commandsOf = (items: readonly Unstable_TriggerItem[]) =>
  items.map(item => (item.metadata as { command?: string })?.command)

const groupsOf = (items: readonly Unstable_TriggerItem[]) =>
  new Set(items.map(item => (item.metadata as { group?: string })?.group))

function harness(gateway: HermesGateway, options: { locale?: string; profile?: string } = {}) {
  const api: { search?: (query: string) => readonly Unstable_TriggerItem[] } = {}
  const { locale, profile } = options

  function Probe() {
    const { adapter } = useSlashCompletions({ gateway, profile })
    api.search = adapter?.search

    return null
  }

  render(
    <I18nProvider configClient={null} initialLocale={locale}>
      <Probe />
    </I18nProvider>
  )

  return api as { search: (query: string) => readonly Unstable_TriggerItem[] }
}

/** Drive the adapter until its async fetch has settled into `search`'s result. */
async function completions(api: { search: (query: string) => readonly Unstable_TriggerItem[] }, query: string) {
  await act(async () => {
    api.search(query)
    await Promise.resolve()
  })

  // The debounce is skipped only for cached queries; give the timer a beat.
  await act(async () => {
    await new Promise(resolve => setTimeout(resolve, 120))
  })

  return api.search(query)
}

afterEach(() => {
  cleanup()
  queryClient.clear()
})

describe('useSlashCompletions', () => {
  it('serves the bare-slash catalog from cache instead of re-requesting it', async () => {
    const request = vi.fn().mockResolvedValue(CATALOG)
    const api = harness({ request } as unknown as HermesGateway)

    await completions(api, '')
    expect(request).toHaveBeenCalledTimes(1)

    // Reopening `/` must not hit the gateway again.
    queryClient.setQueryData(['unrelated'], 1)
    await completions(api, '')
    expect(request).toHaveBeenCalledTimes(1)

    // …until something that changes the command set invalidates it.
    await act(async () => invalidateSlashCompletions())
    await completions(api, '')
    expect(request).toHaveBeenCalledTimes(2)
  })

  // A draft has no session yet, so the backend would otherwise scan the LAUNCH
  // profile's skills; the tile's rail-selected profile must ride along (#124651).
  it('scopes a sessionless catalog and typed lookup to the routed profile', async () => {
    const request = vi.fn().mockResolvedValue({ ...CATALOG, items: [] })
    const api = harness({ request } as unknown as HermesGateway, { profile: 's6probe-b' })

    await completions(api, '')
    await completions(api, 'b-only')

    expect(request).toHaveBeenCalledWith('commands.catalog', { profile: 's6probe-b' })
    expect(request).toHaveBeenCalledWith('complete.slash', { text: '/b-only', profile: 's6probe-b' })
  })

  // A `/` typed mid-message is a reference dropped into prose, so the trigger
  // filters the list to skills (use-composer-trigger). A bare mid-message `/`
  // resolves to the same empty query as an opening `/`, so that filter runs
  // over the catalog — which listed no skill-group rows at all, leaving the
  // inline popover empty. Asserted through isSkillItem, the real predicate.
  it('leaves only skills for a mid-message slash', async () => {
    const request = vi.fn().mockResolvedValue(CATALOG)
    const api = harness({ request } as unknown as HermesGateway)

    const inline = (await completions(api, '')).filter(isSkillItem)

    expect(inline.map(item => (item.metadata as { command?: string })?.command)).toEqual(['/work'])
  })

  // An alphabetical `/` menu buries the skills someone runs daily under the
  // ones that shipped with Hermes and were never opened.
  it('orders skills by use and hides never-used built-ins on a bare slash', async () => {
    const request = vi.fn().mockResolvedValue(RANKED_CATALOG)
    const api = harness({ request } as unknown as HermesGateway)

    const skills = commandsOf((await completions(api, '')).filter(isSkillItem))

    expect(skills).toEqual(['/work', '/research', '/docx'])
  })

  // Typing is a search, and a search that hides a match is broken. Order
  // stays the backend's (fuzzy score, then usage) — a second client usage
  // sort is what buried `/review` under skills.
  it('keeps backend order on a typed query and does not hide matches', async () => {
    const request = vi.fn().mockImplementation((method: string) =>
      Promise.resolve(
        method === 'commands.catalog'
          ? RANKED_CATALOG
          : {
              items: [
                {
                  text: '/research-paper-writing',
                  display: '/research-paper-writing',
                  kind: 'skill',
                  meta: 'Write a paper'
                },
                { text: '/research', display: '/research', kind: 'skill', meta: 'Look it up' }
              ]
            }
      )
    )

    const api = harness({ request } as unknown as HermesGateway)

    expect(commandsOf(await completions(api, 'research'))).toEqual(['/research-paper-writing', '/research'])
  })

  it('keeps a registry command in Commands even when the desktop table has no row', async () => {
    const request = vi.fn().mockImplementation((method: string) =>
      Promise.resolve(
        method === 'commands.catalog'
          ? CATALOG
          : {
              items: [
                { text: '/refine', display: '/refine', kind: 'command', meta: 'Review this conversation' },
                { text: '/docx', display: '/docx', kind: 'skill', meta: 'Edit Word documents' },
                { text: '/compress', display: '/compress', kind: 'command', meta: 'Compress context' }
              ]
            }
      )
    )

    const api = harness({ request } as unknown as HermesGateway)
    const items = await completions(api, 're')

    const groupOf = (command: string) =>
      (items.find(item => (item.metadata as { command?: string })?.command === command)?.metadata as { group?: string })
        ?.group

    expect(commandsOf(items)).toEqual(['/refine', '/compress', '/docx'])
    expect(groupOf('/refine')).toBe('Commands')
    expect(groupOf('/compress')).toBe('Commands')
    expect(groupOf('/docx')).toBe('Skills')
  })

  // A curated `desktop.slash_menu` replaces the whole bare-`/` list: exactly its
  // rows, in file order, under one header, with the config descriptions — but
  // only rows this profile's catalog actually offers. Here `/premium` and
  // `/deliberar` exist (skills installed), and a row naming a command the
  // profile lacks (`/fantasma`) is dropped rather than shown disabled.
  it('shows a curated menu row only when the profile has that command', async () => {
    const menu = [...CURATED_MENU, ['/fantasma', 'Não existe']]

    const request = vi.fn().mockResolvedValue({
      ...MENU_CATALOG,
      pairs: [...MENU_CATALOG.pairs, ['/premium', 'Premium skill'], ['/deliberar', 'Debate skill']],
      menu
    })

    const api = harness({ request } as unknown as HermesGateway)

    const items = await completions(api, '')

    expect(commandsOf(items)).toEqual(CURATED_MENU.map(([command]) => command))
    expect(groupsOf(items)).toEqual(new Set([en.commandCenter.commands]))
    expect((items[0].metadata as { meta?: string })?.meta).toBe('Premium')
  })

  // O cabeçalho do grupo é a chave i18n da paleta, não um literal: sob `fr` ele
  // acompanha o locale, o que um texto fixo não faria.
  it('localizes the curated menu header instead of a hardcoded literal', async () => {
    const request = vi.fn().mockResolvedValue({ ...MENU_CATALOG, menu: CURATED_MENU })
    const api = harness({ request } as unknown as HermesGateway, { locale: 'fr' })

    const items = await completions(api, '')

    expect(commandsOf(items).length).toBeGreaterThan(0)
    expect(fr.commandCenter.commands).not.toBe(en.commandCenter.commands)
    expect(groupsOf(items)).toEqual(new Set([fr.commandCenter.commands]))
  })

  // The bug behind D-105: a bot without the `premium` skill must never offer
  // `/premium` (or `/deliberar`), because picking it would do nothing. The
  // native rows the profile does have stay exactly where the config put them.
  it('drops curated rows the profile lacks and keeps the ones it has', async () => {
    const request = vi.fn().mockResolvedValue({ ...MENU_CATALOG, menu: CURATED_MENU })
    const api = harness({ request } as unknown as HermesGateway)

    const items = await completions(api, '')

    expect(commandsOf(items)).toEqual(['/btw', '/stop', '/compress', '/new'])
    expect(commandsOf(items)).not.toContain('/premium')
    expect(commandsOf(items)).not.toContain('/deliberar')
    expect(groupsOf(items)).toEqual(new Set([en.commandCenter.commands]))
  })

  // If every curated row is missing here, the popover must not turn into an
  // empty headed menu — it falls back to today's full catalog.
  it('falls back to the full catalog when no curated row exists in the profile', async () => {
    const request = vi.fn().mockResolvedValue({
      ...MENU_CATALOG,
      menu: [
        ['/premium', 'Premium'],
        ['/deliberar', 'Debate entre modelos']
      ]
    })

    const api = harness({ request } as unknown as HermesGateway)

    const items = await completions(api, '')

    expect(commandsOf(items)).toEqual(['/new', '/btw', '/stop', '/compress'])
    expect((items[0].metadata as { group?: string })?.group).toBe('Session')
  })

  // An alias of the same command counts as present: the catalog lists the skill
  // only under `/premium-pro` (canonical `/premium`), and the menu row for
  // `/premium` still matches.
  it('matches a curated row through a catalog alias', async () => {
    const request = vi.fn().mockResolvedValue({
      ...MENU_CATALOG,
      canon: { '/premium-pro': '/premium' },
      pairs: [...MENU_CATALOG.pairs, ['/premium-pro', 'Premium via alias']],
      menu: [
        ['/premium', 'Premium'],
        ['/deliberar', 'Debate entre modelos']
      ]
    })

    const api = harness({ request } as unknown as HermesGateway)

    expect(commandsOf(await completions(api, ''))).toEqual(['/premium'])
  })

  // Typing stays a search over the full backend list: an unlisted command still
  // completes even when a curated menu owns the bare `/`.
  it('still finds an unlisted command by typing when a curated menu exists', async () => {
    const request = vi
      .fn()
      .mockImplementation((method: string) =>
        Promise.resolve(
          method === 'commands.catalog'
            ? { ...CATALOG, menu: [['/premium', 'Premium']] }
            : { items: [{ text: '/resume', display: '/resume', kind: 'command', meta: 'Resume a session' }] }
        )
      )

    const api = harness({ request } as unknown as HermesGateway)

    expect(commandsOf(await completions(api, 'res'))).toContain('/resume')
  })
})
