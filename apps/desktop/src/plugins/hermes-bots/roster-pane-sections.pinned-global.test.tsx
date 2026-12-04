/**
 * Pinned is ONE band at the top of the whole roster, never one per gateway
 * bucket. A pinned bot is drawn once, in the global band, without its owning
 * gateway; a bucket whose bots are ALL pinned disappears instead of becoming an
 * empty heading, and a mixed bucket counts only its unpinned rows.
 */

import type * as HermesSdk from '@hermes/plugin-sdk'
import { cleanup, render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { translateBots } from './i18n-test-helper'

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<typeof HermesSdk>()

  return {
    ...sdk,
    usePluginI18n: () => translateBots
  }
})

vi.mock('./data', async importOriginal => {
  const data = await importOriginal<typeof DataModule>()

  return { ...data }
})

vi.mock('./user-sections', async importOriginal => {
  const sections = await importOriginal<typeof UserSectionsModule>()

  return { ...sections }
})

const { useBots } = await import('./i18n')
const { rosterSectionRenderers } = await import('./roster-pane-sections')

import type * as DataModule from './data'
import type { BotMeta, GroupChat, RosterRow } from './types'
import type * as UserSectionsModule from './user-sections'

// Radix/Tip call these on mount; jsdom lacks them.
beforeAll(() => {
  Element.prototype.scrollIntoView = vi.fn()
  Element.prototype.hasPointerCapture = vi.fn(() => false)
  Element.prototype.releasePointerCapture = vi.fn()
})

afterEach(() => {
  cleanup()
})

const PINNED_LABEL = translateBots('roster.pinned')

const bot = (name: string): RosterRow => ({ name })

// The full derived row shape: `renderPinnedBand` reads the pane's real
// `rosterRows`, and these rows double as user-section rows.
const botRow = (name: string) => ({ active: false, activity: 0, bot: bot(name), kind: 'bot' as const, pinned: false })
const botRows = (names: string[]) => names.map(botRow)

type Rows = ReturnType<typeof botRow>[]

interface HarnessProps {
  allMeta: Record<string, BotMeta>
  groupRooms?: Record<string, GroupChat>
  render: (api: ReturnType<typeof rosterSectionRenderers>) => ReactNode
  rows: Rows
  rosterRows?: Rows
  sections?: { id: string; name: string }[]
}

function Harness({ allMeta, groupRooms = {}, render: draw, rows, rosterRows, sections = [] }: HarnessProps) {
  const b = useBots()

  const api = rosterSectionRenderers({
    allMeta,
    b,
    dragging: null,
    groupRooms,
    renderBotRow: (row, keyPrefix) => (
      <div data-bot={row.name} key={`${keyPrefix}${row.name}`}>
        {row.name}
      </div>
    ),
    renderGroupRow: () => null,
    roster: rows.map(row => row.bot),
    rosterRows: rosterRows ?? rows,
    rosterSectionCollapsed: () => false,
    setSectionDialog: () => undefined,
    sortedGroupRows: [],
    toggleRosterSection: () => undefined,
    userSections: sections
  })

  return <div>{draw(api)}</div>
}

const gatewaySection = (id: string, rows: Rows) => ({
  id,
  option: { connectionId: id, label: `GW ${id}` },
  rows
})

const occurrences = (container: HTMLElement, name: string) =>
  container.querySelectorAll(`[data-bot="${name}"]`).length

describe('roster sections — global pinned band', () => {
  it('hoists every pinned bot into one band and out of its bucket', () => {
    const allMeta: Record<string, BotMeta> = { 'a-pinned': { pinned: true }, 'b-pinned': { pinned: true } }
    const aRows = botRows(['a-pinned', 'a-free'])
    const bRows = botRows(['b-pinned', 'b-free'])
    const rosterRows = [...aRows, ...bRows]

    const band = render(
      <Harness allMeta={allMeta} render={api => api.renderPinnedBand()} rosterRows={rosterRows} rows={rosterRows} />
    )

    // One Pinned heading, and each pinned bot appears exactly once in it.
    expect(band.getAllByText(PINNED_LABEL)).toHaveLength(1)
    expect(occurrences(band.container, 'a-pinned')).toBe(1)
    expect(occurrences(band.container, 'b-pinned')).toBe(1)
    band.unmount()

    const bucket = render(
      <Harness
        allMeta={allMeta}
        render={api => api.renderUserSections(aRows, 'gw-a:')}
        rosterRows={rosterRows}
        rows={aRows}
      />
    )

    // The bucket holds no Pinned heading and no pinned bot: only its free row.
    expect(bucket.queryByText(PINNED_LABEL)).toBeNull()
    expect(occurrences(bucket.container, 'a-pinned')).toBe(0)
    expect(occurrences(bucket.container, 'a-free')).toBe(1)
  })

  it('drops a bucket whose bots are all pinned', () => {
    const rows = botRows(['solo-pinned'])

    const view = render(
      <Harness
        allMeta={{ 'solo-pinned': { pinned: true } }}
        render={api => api.renderGatewaySection(gatewaySection('gw-x', rows))}
        rows={rows}
      />
    )

    expect(view.container.firstElementChild?.childElementCount).toBe(0)
    expect(view.queryByText('GW gw-x')).toBeNull()
  })

  it('counts only the unpinned rows in a mixed bucket heading', () => {
    const rows = botRows(['mixed-pinned', 'mixed-free-1', 'mixed-free-2'])

    const view = render(
      <Harness
        allMeta={{ 'mixed-pinned': { pinned: true } }}
        render={api => api.renderGatewaySection(gatewaySection('gw-m', rows))}
        rows={rows}
      />
    )

    const heading = view.container.querySelector('button')

    expect(heading?.textContent).toContain('GW gw-m')
    expect(heading?.querySelector('.tabular-nums')?.textContent).toBe('2')
    expect(occurrences(view.container, 'mixed-pinned')).toBe(0)
    expect(occurrences(view.container, 'mixed-free-1')).toBe(1)
    expect(occurrences(view.container, 'mixed-free-2')).toBe(1)
  })

  it('renders no band when nothing is pinned', () => {
    const rows = botRows(['plain-a', 'plain-b'])

    const view = render(<Harness allMeta={{}} render={api => api.renderPinnedBand()} rows={rows} />)

    expect(view.container.firstElementChild?.childElementCount).toBe(0)
    expect(view.queryByText(PINNED_LABEL)).toBeNull()
  })

  it('keeps the flat list pinned-free, without duplicating the pinned bot', () => {
    const rows = botRows(['flat-pinned', 'flat-free-1', 'flat-free-2'])

    const view = render(
      <Harness
        allMeta={{ 'flat-pinned': { pinned: true } }}
        render={api => api.renderUserSections(rows)}
        rows={rows}
      />
    )

    expect(view.queryByText(PINNED_LABEL)).toBeNull()
    expect(occurrences(view.container, 'flat-pinned')).toBe(0)
    expect(occurrences(view.container, 'flat-free-1')).toBe(1)
    expect(occurrences(view.container, 'flat-free-2')).toBe(1)
  })
})
