/**
 * Dropping a pinned bot into a section (or Unassigned) has to unpin it BEFORE
 * the move. The Pinned block is derived from metadata, so without that first
 * write the row jumps back to the top and the drop looks like a no-op.
 *
 * The test drives the real `rosterSectionRenderers` callback through the real
 * `SectionDropZone`: the drop only reaches the handler when the zone is armed
 * by `$draggingBot`, which is exactly the UI path.
 */

import type * as HermesSdk from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render } from '@testing-library/react'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { translateBots } from './i18n-test-helper'

const { chamadas } = vi.hoisted(() => ({ chamadas: [] as string[] }))

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<typeof HermesSdk>()

  return {
    ...sdk,
    usePluginI18n: () => translateBots
  }
})

vi.mock('./data', async importOriginal => {
  const data = await importOriginal<typeof DataModule>()

  return {
    ...data,
    saveBotMeta: async (_bot: RosterRow, patch: Record<string, unknown>) => {
      chamadas.push(`saveBotMeta:${String(patch.pinned)}`)

      return { serverOutcome: 'persisted', serverPersisted: true }
    }
  }
})

vi.mock('./user-sections', async importOriginal => {
  const sections = await importOriginal<typeof UserSectionsModule>()

  return {
    ...sections,
    moveBotsToSection: async (_bots: RosterRow[], sectionId: null | string) => {
      chamadas.push(`moveBotsToSection:${sectionId ?? 'unassigned'}`)
    }
  }
})

const { botRosterKey } = await import('./data')
const { useBots } = await import('./i18n')
const { rosterSectionRenderers } = await import('./roster-pane-sections')
const { $draggingBot, BOT_DRAG_MIME } = await import('./user-sections')

import type * as DataModule from './data'
import type { BotMeta, GroupChat, RosterRow } from './types'
import type * as UserSectionsModule from './user-sections'

// Radix (DropdownMenu/ContextMenu) calls these on open; jsdom lacks them.
beforeAll(() => {
  Element.prototype.scrollIntoView = vi.fn()
  Element.prototype.hasPointerCapture = vi.fn(() => false)
  Element.prototype.releasePointerCapture = vi.fn()
})

beforeEach(() => {
  chamadas.length = 0
})

afterEach(() => {
  cleanup()
  $draggingBot.set(null)
})

const bot = (name: string): RosterRow => ({ name })
const botRow = (name: string) => ({ bot: bot(name), kind: 'bot' as const })

interface HarnessProps {
  allMeta: Record<string, BotMeta>
  groupRooms?: Record<string, GroupChat>
  rows: ReturnType<typeof botRow>[]
  sections: { id: string; name: string }[]
}

function Harness({ allMeta, groupRooms = {}, rows, sections }: HarnessProps) {
  const b = useBots()
  const dragging = botRosterKey(rows[0].bot)

  const { renderUserSections } = rosterSectionRenderers({
    allMeta,
    b,
    dragging,
    groupRooms,
    renderBotRow: (row, keyPrefix) => <div key={keyPrefix}>{row.name}</div>,
    renderGroupRow: () => null,
    roster: rows.map(row => row.bot),
    rosterSectionCollapsed: () => false,
    setSectionDialog: () => undefined,
    sortedGroupRows: [],
    toggleRosterSection: () => undefined,
    userSections: sections
  })

  return <div>{renderUserSections(rows)}</div>
}

function mount(props: HarnessProps) {
  $draggingBot.set(botRosterKey(props.rows[0].bot))

  return render(<Harness {...props} />)
}

function dropZone(container: HTMLElement, label: string) {
  const zone = [...container.querySelectorAll<HTMLElement>('[data-slot="bots-section"]')].find(node =>
    node.textContent?.includes(label)
  )

  if (!zone) {
    throw new Error(`no drop zone for ${label}`)
  }

  return zone
}

function drop(container: HTMLElement, label: string, key: string) {
  fireEvent.drop(dropZone(container, label), {
    dataTransfer: {
      dropEffect: 'move',
      getData: () => key,
      types: [BOT_DRAG_MIME]
    }
  })
}

describe('roster sections — dropping a pinned bot', () => {
  it('unpins before moving to a named section', async () => {
    const botA = bot('bot-a')

    const { container } = mount({
      allMeta: { 'bot-a': { pinned: true } },
      rows: [botRow('bot-a')],
      sections: [{ id: 'repo-a', name: 'Repo A' }]
    })

    drop(container, 'Repo A', botRosterKey(botA))

    await vi.waitFor(() => expect(chamadas).toContain('moveBotsToSection:repo-a'))

    expect(chamadas).toEqual(['saveBotMeta:false', 'moveBotsToSection:repo-a'])
  })

  it('unpins before moving to Unassigned', async () => {
    const botA = bot('bot-a')

    const { container } = mount({
      allMeta: { 'bot-a': { pinned: true }, 'bot-b': {} },
      rows: [botRow('bot-a'), botRow('bot-b')],
      sections: [{ id: 'repo-a', name: 'Repo A' }]
    })

    drop(container, 'Unassigned', botRosterKey(botA))

    await vi.waitFor(() => expect(chamadas).toContain('moveBotsToSection:unassigned'))

    expect(chamadas).toEqual(['saveBotMeta:false', 'moveBotsToSection:unassigned'])
  })

  it('writes no pin update for a bot that is already unpinned', async () => {
    const botA = bot('bot-a')

    const { container } = mount({
      allMeta: { 'bot-a': {} },
      rows: [botRow('bot-a')],
      sections: [{ id: 'repo-a', name: 'Repo A' }]
    })

    drop(container, 'Repo A', botRosterKey(botA))

    await vi.waitFor(() => expect(chamadas).toContain('moveBotsToSection:repo-a'))

    expect(chamadas).toEqual(['moveBotsToSection:repo-a'])
  })
})
