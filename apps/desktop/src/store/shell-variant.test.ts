// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'

// Cold launches must re-evaluate persisted state; a static import would reuse
// the first launch's singleton and cannot exercise this module-loading boundary.

vi.mock('./desktop-metrics', () => ({
  DESKTOP_BUTTON_ACTIONS: { sidebarEnableSettings: 'enable', sidebarDisable: 'disable' },
  recordAction: vi.fn(),
  recordFeatureToggle: vi.fn()
}))

const shellKey = 'hermes.desktop.agentShell.v1'
const paintedShell = () => document.documentElement.getAttribute('data-shell')

let uninstall: (() => void) | undefined

async function launch(search = '') {
  uninstall?.()
  vi.resetModules()
  window.history.replaceState(null, '', `/${search}`)
  const shell = await import('./shell-variant')
  uninstall = shell.installShellAttribute()

  return shell
}

afterEach(() => {
  uninstall?.()
  uninstall = undefined
  localStorage.removeItem(shellKey)
  window.history.replaceState(null, '', '/')
  delete document.documentElement.dataset.shell
  vi.resetModules()
})

it('boots the classic shell when no choice is stored', async () => {
  const { $portalPreferred, $portalShell } = await launch()
  expect($portalPreferred.get()).toBe(false)
  expect($portalShell.get()).toBe(false)
  expect(paintedShell()).toBeNull()
})

it('ignores a stored opt-in on boot, so a browser that chose the redesign opens classic', async () => {
  localStorage.setItem(shellKey, 'true')
  const next = await launch()
  expect(next.$portalPreferred.get()).toBe(false)
  expect(next.$portalShell.get()).toBe(false)
  expect(paintedShell()).toBeNull()
})

it('marks <html> classic on load and follows an in-session choice (kept for the redesign units)', async () => {
  localStorage.setItem(shellKey, 'true')
  const classic = await launch()
  expect(paintedShell()).toBeNull()
  classic.setPortalPreferred(true)
  expect(paintedShell()).toBe('portal')
  classic.setPortalPreferred(false)
  expect(paintedShell()).toBeNull()
})

it('keeps the popped-out Browser window classic without changing the preference', async () => {
  const browser = await launch('?win=browser&tab=t1')
  expect(browser.$portalPreferred.get()).toBe(false)
  expect(browser.$portalShell.get()).toBe(false)
  expect(paintedShell()).toBeNull()
})

it('forces classic for this load with ?shell=classic without overwriting the stored choice', async () => {
  localStorage.setItem(shellKey, 'true')
  const forced = await launch('?shell=classic')
  expect(forced.$portalPreferred.get()).toBe(false)
  expect(forced.$portalShell.get()).toBe(false)
  expect(paintedShell()).toBeNull()
  expect(localStorage.getItem(shellKey)).toBe('true')

  // An explicit click still persists even though this load already renders classic.
  forced.setPortalPreferred(false)
  expect(localStorage.getItem(shellKey)).toBe('false')
})

it('ignores ?shell=redesign and opens the classic shell', async () => {
  localStorage.setItem(shellKey, 'false')
  const forced = await launch('?shell=redesign')
  expect(forced.$portalPreferred.get()).toBe(false)
  expect(forced.$portalShell.get()).toBe(false)
  expect(paintedShell()).toBeNull()
  expect(localStorage.getItem(shellKey)).toBe('false')
})

it('keeps classic on boot while ?shell=redesign is forced, then follows an in-session flip', async () => {
  localStorage.setItem(shellKey, 'false')
  const forced = await launch('?shell=redesign')
  expect(forced.$portalPreferred.get()).toBe(false)

  forced.setPortalPreferred(true)
  expect(forced.$portalPreferred.get()).toBe(true)
  expect(forced.$portalShell.get()).toBe(true)
  expect(paintedShell()).toBe('portal')
  expect(localStorage.getItem(shellKey)).toBe('true')
})

it('renders the classic shell in the chromeless HUD window on boot', async () => {
  const hud = await launch('?win=hud')
  expect(hud.$portalShell.get()).toBe(false)
  expect(paintedShell()).toBeNull()
})

it('resolves classic on boot while PORTAL_SHELL_RELEASE_ENABLED is false', async () => {
  const { resolvePortalPreferred, rendersPortalShell } = await launch()

  // Stored/forced inputs never paint the redesign while the switch is off.
  expect(resolvePortalPreferred(null, null, false)).toBe(false)
  expect(resolvePortalPreferred(false, null, false)).toBe(false)
  expect(resolvePortalPreferred(null, true, false)).toBe(false)
  expect(resolvePortalPreferred(null, false, false)).toBe(false)
  expect(rendersPortalShell(null, false)).toBe(false)

  // An in-session choice still resolves, so the redesign's units stay testable.
  expect(resolvePortalPreferred(true, null, false)).toBe(true)
  expect(rendersPortalShell(true, false)).toBe(true)
  expect(rendersPortalShell(null, true)).toBe(true)
})
