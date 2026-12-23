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

it('boots the classic shell while the redesign is off release', async () => {
  const { $portalPreferred, $portalShell } = await launch()
  expect($portalPreferred.get()).toBe(false)
  expect($portalShell.get()).toBe(false)
  expect(paintedShell()).toBeNull()
})

it('ignores a stored portal opt-in while the redesign is off release', async () => {
  localStorage.setItem(shellKey, 'true')
  const { $portalPreferred, $portalShell } = await launch()
  expect($portalPreferred.get()).toBe(false)
  expect($portalShell.get()).toBe(false)
  expect(paintedShell()).toBeNull()
  expect(localStorage.getItem(shellKey)).toBe('true')
})

it('honors a stored classic rollback', async () => {
  localStorage.setItem(shellKey, 'false')
  const { $portalPreferred, $portalShell } = await launch()
  expect($portalPreferred.get()).toBe(false)
  expect($portalShell.get()).toBe(false)
})

it('previews the redesign with ?shell=redesign while off release without overwriting the stored choice', async () => {
  localStorage.setItem(shellKey, 'false')
  const preview = await launch('?shell=redesign')
  expect(preview.$portalPreferred.get()).toBe(true)
  expect(preview.$portalShell.get()).toBe(true)
  expect(paintedShell()).toBe('portal')
  expect(localStorage.getItem(shellKey)).toBe('false')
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

it('keeps the popped-out Browser window classic', async () => {
  const browser = await launch('?win=browser&tab=t1')
  expect(browser.$portalShell.get()).toBe(false)
  expect(paintedShell()).toBeNull()
})

it('keeps the HUD classic while off release, and the forced preview still paints the redesign', async () => {
  const hud = await launch('?win=hud')
  expect(hud.$portalShell.get()).toBe(false)
  expect(paintedShell()).toBeNull()

  const preview = await launch('?win=hud&shell=redesign')
  expect(preview.$portalShell.get()).toBe(true)
  expect(paintedShell()).toBe('portal')
})

it('falls back to classic when PORTAL_SHELL_RELEASE_ENABLED is false but keeps the forced preview', async () => {
  const { resolvePortalPreferred, rendersPortalShell } = await launch()

  expect(resolvePortalPreferred(null, null, false)).toBe(false)
  expect(resolvePortalPreferred(true, null, false)).toBe(false)
  expect(resolvePortalPreferred(false, null, false)).toBe(false)
  expect(resolvePortalPreferred(null, true, false)).toBe(true)
  expect(rendersPortalShell(null, false)).toBe(false)
  expect(rendersPortalShell(true, false)).toBe(false)

  const preview = await launch('?shell=redesign')

  expect(preview.rendersPortalShell(null, false)).toBe(true)
})
