/**
 * The Sessions sidebar pane leads its strip with the bee.bot brand mark (the
 * logged-in tab icon, item 5) and the app's favicon links point at that same
 * asset (item 6).
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

const { registry } = await import('@/contrib/registry')

await import('./controller')

describe('the Sessions pane tab lead', () => {
  it('renders the bee.bot brand mark', () => {
    const sessions = registry.getArea('panes').find(c => c.id === 'sessions')!
    const tabLead = (sessions.data as { tabLead?: () => ReactNode }).tabLead

    expect(tabLead).toBeTypeOf('function')

    const markup = renderToStaticMarkup(<>{tabLead!()}</>)

    expect(markup).toContain('<img')
    expect(markup).toContain('beebot-icon.png')

    // The lead must be at least 24px (the card minimum) so it reads beside
    // SESSIONS, not as a 15px speck: `size-6`, or an explicit `h-6 w-6` pair.
    expect(markup).toMatch(/\b(size-6|h-6\b[^"]*\bw-6\b|w-6\b[^"]*\bh-6\b)\b/)
  })
})

describe('the desktop favicon', () => {
  it('points every icon link at the bee.bot mark', () => {
    const html = readFileSync(resolve(process.cwd(), 'index.html'), 'utf8')

    expect(html).toMatch(/<link rel="icon"[^>]*href="\/beebot-icon\.png"/)
    expect(html).toMatch(/<link rel="apple-touch-icon"[^>]*href="\/beebot-icon\.png"/)
    expect(html).toMatch(/<link rel="shortcut icon"[^>]*href="\/beebot-icon\.png"/)
  })
})
