import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { atom } from 'nanostores'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ConfirmHost } from '@/components/confirm-host'
import { $firstRunRemoteSetupOpen, FirstRunRemoteSetupHost } from '@/components/shell-modal-hosts'
import type { DesktopAgentRoster, DesktopConnectionsRegistry } from '@/global'
import { $confirmRequest } from '@/store/confirm'
import { _resetConnectionSocketsForTests, reportConnectionSocket } from '@/store/connection-sockets'

import { ProfileRail } from './profile-switcher'

// The fleet rail: with several registered gateways, every gateway's agents sit
// on the one strip — the active gateway's squares exactly as before, the rest
// as at-rest groups behind a hairline + kind glyph. Clicking an at-rest square
// performs the same re-home the statusbar switcher does, on that exact
// (gateway, profile). Single-gateway rendering must stay byte-identical.

const navigate = vi.fn()
const selectConnection = vi.fn()
const selectProfile = vi.fn()
const getAgentRoster = vi.fn()
const openWindow = vi.fn()

vi.mock('react-router', () => ({
  useNavigate: () => navigate
}))

vi.mock('@/i18n', () => ({
  useI18n: () => ({
    t: {
      common: { cancel: 'Cancel', confirm: 'Confirm', delete: 'Delete', done: 'Done', loading: 'Loading' },
      errors: { genericFailure: 'Something went wrong' },
      profiles: {
        actions: 'Actions',
        allProfiles: 'All profiles',
        autoColor: 'Auto',
        color: 'Color…',
        colorFor: 'Color',
        connectGateway: 'Manage gateways…',
        editSoul: 'Edit SOUL.md…',
        openInNewWindow: 'Open in new window',
        setAsDefault: 'Set as default',
        exportProfile: 'Export profile…',
        failedLoadSoul: 'Failed to load SOUL.md',
        failedSaveSoul: 'Failed to save SOUL.md',
        fleet: {
          allOnGateway: 'All profiles on this gateway',
          connectExistingInstead: 'Connect to existing instead',
          deleteOn: (gateway: string) => ` on ${gateway}`,
          gateway: (gateway: string) => `Profiles on ${gateway}`,
          gatewayUnreachable: (gateway: string) => `${gateway} · unreachable`,
          installDeviceConfirm: 'Install locally',
          installDeviceDesc:
            'This will install Hermes locally, then open a fresh session on this computer. Nothing is installed until you confirm.',
          installDeviceTitle: 'Install Hermes on This device?',
          localDevice: 'This device (local backend — installs Hermes if missing, otherwise opens a fresh session)',
          onGateway: (name: string, gateway: string) => `${name} · ${gateway}`,
          switchTo: (name: string, gateway: string) => `Open ${name} on ${gateway}`
        },
        importProfile: 'Import profile…',
        manageProfiles: 'Manage profiles…',
        newProfile: 'New profile',
        remoteOverride: {
          badge: (host: string) => `Runs on ${host}`,
          menuItem: 'Connect to a remote host…'
        },
        renameMenu: 'Rename…',
        saveSoul: 'Save',
        saving: 'Saving…',
        setColor: (color: string) => `Set color ${color}`,
        showAllProfiles: 'Show all profiles',
        soulSaved: 'SOUL.md saved',
        switchConnectionFailed: (name: string) => `Could not connect to ${name}`,
        switchToProfile: (name: string) => `Switch to ${name}`,
        title: 'Profiles'
      },
      composer: { switchProfileFailed: (name: string) => `Couldn’t switch to ${name}` },
      settings: { connections: { kindCloud: 'Cloud', kindLocal: 'This device', kindRemote: 'Remote', kindSsh: 'SSH' } }
    }
  })
}))

const { sortByProfileOrder } = await import('@/lib/profile-order')

vi.mock('@/store/profile', () => ({
  $activeGatewayProfile: atom('default'),
  $profileColors: atom({}),
  $profileCreateRequest: atom(0),
  $profileOrder: atom([]),
  $profiles: atom([{ is_default: true, name: 'default' }]),
  $profileScope: atom('default'),
  // The rail's status summary (profile-dot-state) rides the real session
  // stores, whose import graph reaches $showAllProfiles through layout state.
  $showAllProfiles: atom(false),
  ALL_PROFILES: '*',
  normalizeProfileKey: (name: string) => name,
  prewarmProfilePick: vi.fn(),
  profileLabel: (profile: { display_name?: string; name: string }, machineName?: null | string) =>
    (profile.display_name ?? '').trim() ||
    (profile.name === 'default' && machineName && machineName !== 'This device' ? machineName : profile.name),
  refreshActiveProfile: vi.fn().mockResolvedValue(undefined),
  selectProfile: (name: string) => selectProfile(name),
  setProfileColor: vi.fn(),
  setProfileOrder: vi.fn(),
  setShowAllProfiles: vi.fn(),
  sortByProfileOrder: (profiles: Array<{ name: string }>, order: string[]) =>
    sortByProfileOrder(profiles, order, profile => profile.name)
}))

vi.mock('@/store/connections', () => ({
  $activeConnectionId: atom<null | string>(null),
  $connectionsRegistry: atom<DesktopConnectionsRegistry | null>(null),
  $hasMultipleConnections: atom(false),
  selectConnection: (...args: unknown[]) => selectConnection(...args)
}))

vi.mock('@/store/profile-share', () => ({
  runExportProfileFlow: vi.fn(),
  runImportProfileFlow: vi.fn()
}))

vi.mock('./use-profile-prewarm', () => ({
  useProfilePrewarm: () => ({ cancelPrewarm: vi.fn(), notePointerMove: vi.fn(), startPrewarm: vi.fn() })
}))

vi.mock('./use-profile-rail-refresh-on-active', () => ({
  useProfileRailRefreshOnActive: () => undefined
}))

vi.mock('@/components/remote-setup/first-run', () => ({
  FirstRunRemoteSetup: () => 'Connect to existing Hermes'
}))

vi.mock('@/hermes', () => ({
  getProfileSoul: vi.fn().mockResolvedValue({ content: '' }),
  updateProfileSoul: vi.fn()
}))

vi.mock('@/components/chat/code-editor', () => ({ CodeEditor: () => null }))
vi.mock('../../profiles/create-profile-dialog', () => ({ CreateProfileDialog: () => null }))
vi.mock('../../profiles/delete-profile-dialog', () => ({ DeleteProfileDialog: () => null }))
vi.mock('../../profiles/rename-profile-dialog', () => ({ RenameProfileDialog: () => null }))

const connectionsStore = await import('@/store/connections')
const hasMultipleConnections = connectionsStore.$hasMultipleConnections as ReturnType<typeof atom<boolean>>
const activeConnectionId = connectionsStore.$activeConnectionId as ReturnType<typeof atom<null | string>>

const connectionsRegistry = connectionsStore.$connectionsRegistry as ReturnType<
  typeof atom<DesktopConnectionsRegistry | null>
>

const { $activeGatewayProfile, $profileOrder, $profiles, $profileScope } = await import('@/store/profile')
const activeGatewayProfile = $activeGatewayProfile as ReturnType<typeof atom<string>>
const profiles = $profiles as ReturnType<typeof atom<Array<{ is_default: boolean; name: string }>>>
const profileScope = $profileScope as ReturnType<typeof atom<string>>
const { _resetFleetRosterForTests } = await import('@/store/fleet-roster')
const { $profileSwitchFailure, $profileSwitchPending } = await import('@/store/profile-switch-state')

const registry: DesktopConnectionsRegistry = {
  connections: [
    { id: 'local', kind: 'local', label: 'This device' },
    { id: 'gateway-a', kind: 'remote', label: 'Gateway A', url: 'https://gateway-a.example.com' },
    { id: 'gateway-b', kind: 'ssh', label: 'Gateway B', host: 'gateway-b.example.com' }
  ],
  launchMode: 'primary',
  lastUsed: 'gateway-a',
  primary: 'gateway-a',
  version: 2
} as DesktopConnectionsRegistry

const roster: DesktopAgentRoster = {
  agents: [
    {
      connectionId: 'gateway-a',
      connectionKind: 'remote',
      connectionLabel: 'Gateway A',
      profile: 'default',
      handle: 'hermes-gateway-a'
    },
    {
      connectionId: 'gateway-a',
      connectionKind: 'remote',
      connectionLabel: 'Gateway A',
      profile: 'scout',
      handle: 'scout'
    },
    {
      connectionId: 'local',
      connectionKind: 'local',
      connectionLabel: 'This device',
      profile: 'default',
      handle: 'hermes'
    },
    {
      connectionId: 'local',
      connectionKind: 'local',
      connectionLabel: 'This device',
      profile: 'builder',
      handle: 'builder'
    }
  ],
  sources: [
    { connectionId: 'gateway-a', kind: 'remote', label: 'Gateway A', reachable: true },
    { connectionId: 'local', kind: 'local', label: 'This device', reachable: true },
    { connectionId: 'gateway-b', kind: 'ssh', label: 'Gateway B', reachable: false, error: 'timed out' }
  ]
}

function armFleet() {
  hasMultipleConnections.set(true)
  connectionsRegistry.set(registry)
  activeConnectionId.set('gateway-a')
  profiles.set([
    { is_default: true, name: 'default' },
    { is_default: false, name: 'scout' }
  ])
}

async function renderFleet() {
  const view = render(
    <>
      <ProfileRail />
      <ConfirmHost />
      <FirstRunRemoteSetupHost />
    </>
  )

  // The roster arrives asynchronously via the Electron bridge.
  await act(async () => {
    await Promise.resolve()
    await Promise.resolve()
  })

  return view.container
}

const probeLocalBackend = vi.fn(async () => ({ bootstrapNeeded: false }))

beforeEach(() => {
  getAgentRoster.mockResolvedValue(roster)
  probeLocalBackend.mockResolvedValue({ bootstrapNeeded: false })
  selectConnection.mockResolvedValue(undefined)
  openWindow.mockResolvedValue({ ok: true })
  ;(window as { hermesDesktop?: unknown }).hermesDesktop = { getAgentRoster, openWindow, probeLocalBackend }
})

afterEach(() => {
  cleanup()
  $confirmRequest.set(null)
  $firstRunRemoteSetupOpen.set(false)
  $profileOrder.set([])
  vi.clearAllMocks()
  vi.restoreAllMocks()
  _resetFleetRosterForTests()
  _resetConnectionSocketsForTests()
  hasMultipleConnections.set(false)
  connectionsRegistry.set(null)
  activeConnectionId.set(null)
  activeGatewayProfile.set('default')
  profileScope.set('default')
  profiles.set([{ is_default: true, name: 'default' }])
  delete (window as { hermesDesktop?: unknown }).hermesDesktop
})

// Scroll-edge mask, drag reorder and long-press recolor are square-path gestures,
// off behind ALWAYS_CONDENSED: the rail only renders the named dropdown now.
function openRailMenu() {
  fireEvent.pointerDown(screen.getByRole('button', { name: 'Profiles' }), { button: 0, ctrlKey: false })
}

function gatewayMenuGroup(connectionId: string) {
  // The dropdown portals to body, outside the render container.
  return document.querySelector(
    `[data-slot="profile-dropdown-gateway"][data-connection-id="${connectionId}"]`
  ) as HTMLElement
}

describe('ProfileRail local profile switch', () => {
  it('marks the picked row busy while it activates, then failed when the switch rejects', () => {
    profiles.set([
      { is_default: true, name: 'default' },
      { is_default: false, name: 'ops' }
    ])
    render(<ProfileRail />)
    openRailMenu()
    const row = () => screen.getByRole('menuitemradio', { name: /^ops/ })

    act(() => $profileSwitchPending.set('ops'))
    expect(row().getAttribute('aria-busy')).toBe('true')

    act(() => {
      $profileSwitchPending.set(null)
      $profileSwitchFailure.set({ profile: 'ops', retry: vi.fn() })
    })
    expect(row().getAttribute('aria-busy')).toBeNull()
    expect(row().textContent).toContain('Couldn’t switch to ops')

    act(() => $profileSwitchFailure.set(null))
    expect(screen.getByRole('menuitemradio', { name: 'ops' })).toBeTruthy()
  })
})

describe('ProfileRail fleet mode', () => {
  it('keeps right-click launch routes exact without selecting a profile', async () => {
    armFleet()
    activeConnectionId.set('local')
    profiles.set([
      { is_default: true, name: 'default' },
      { is_default: false, name: 'builder' }
    ])
    await renderFleet()

    for (const target of [
      { label: 'builder', connectionId: null, profile: 'builder' },
      { label: 'scout · Gateway A', connectionId: 'gateway-a', profile: 'scout' },
      { label: 'Gateway A', connectionId: 'gateway-a', profile: 'default' }
    ]) {
      openRailMenu()
      fireEvent.contextMenu(
        screen.getByRole(target.connectionId ? 'menuitem' : 'menuitemradio', { name: target.label })
      )
      await act(async () => fireEvent.click(screen.getByRole('menuitem', { name: 'Open in new window' })))
      expect(openWindow).toHaveBeenLastCalledWith({ connectionId: target.connectionId, profile: target.profile })
      expect(selectProfile).not.toHaveBeenCalled()
      expect(selectConnection).not.toHaveBeenCalled()
      fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' })
    }
  })

  it('keeps the custom named-profile order when a source becomes inactive', async () => {
    armFleet()
    profiles.set([...profiles.get(), { name: 'editor', is_default: false }])
    getAgentRoster.mockResolvedValue({
      ...roster,
      agents: [
        ...roster.agents,
        {
          connectionId: 'gateway-a',
          connectionKind: 'remote',
          connectionLabel: 'Gateway A',
          profile: 'editor',
          handle: 'editor'
        }
      ]
    })
    $profileOrder.set(['scout', 'editor'])
    await renderFleet()
    openRailMenu()

    const labels = () =>
      Array.from(
        document.querySelectorAll(
          '[data-slot="profile-dropdown-gateway"][data-connection-id="gateway-a"] [role="menuitem"], ' +
            '[role="menuitemradio"]'
        )
      ).map(node => (node.textContent ?? '').split(' · ')[0].trim())

    const activeOrder = labels()

    await act(async () => {
      activeConnectionId.set('local')
      profiles.set([])
    })

    // Active gateway-a radios (default, scout, editor) become its at-rest menu
    // rows in the same custom order.
    expect(labels()).toEqual(activeOrder)
  })

  it('never renders the outgoing source’s rows under an incoming source whose profile read failed', async () => {
    armFleet()
    await renderFleet()
    openRailMenu()

    await act(async () => {
      activeConnectionId.set('local')
      profiles.set([]) // No successful REST result on the incoming source (e.g. 401).
    })

    expect(within(screen.getByRole('menu')).queryByRole('menuitemradio', { name: /scout/ })).toBeNull()
    // The outgoing gateway keeps its own roster rows, at rest.
    expect(
      within(gatewayMenuGroup('gateway-a')).getByRole('menuitem', { name: 'scout · Gateway A' })
    ).toBeTruthy()
  })

  it('stays on the single-gateway path with one registered gateway', async () => {
    const container = await renderFleet()

    expect(getAgentRoster).not.toHaveBeenCalled()
    expect(screen.queryByRole('group', { name: /^Profiles on/ })).toBeNull()
    expect(container.querySelector('[data-slot="profile-rail-divider"]')).toBeNull()
    expect(screen.getByRole('button', { name: 'Manage gateways…' })).toBeTruthy()
  })

  it('lays every other gateway in the menu as an at-rest group, in switcher order', async () => {
    armFleet()
    await renderFleet()

    // Fleet pill: "all on this gateway" replaces the default↔all toggle.
    expect(screen.getByRole('button', { name: 'All profiles on this gateway' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Manage gateways…' })).toBeNull()

    openRailMenu()

    expect(getAgentRoster).toHaveBeenCalledTimes(1)

    const groups = Array.from(document.querySelectorAll('[data-slot="profile-dropdown-gateway"]')).map(node =>
      node.getAttribute('data-connection-id')
    )

    // Registry order for the rest groups — This device first (switcher
    // order), then by label — with the active gateway (Gateway A) as radio
    // rows above them, never pulled into the at-rest list.
    expect(groups).toEqual(['local', 'gateway-b'])

    // Every group is headed by its kind glyph.
    const local = gatewayMenuGroup('local')

    expect(within(local).getByText('This device')).toBeTruthy()

    const localDevice = within(local).getByRole('menuitem', {
      name: 'This device (local backend — installs Hermes if missing, otherwise opens a fresh session)'
    })

    expect(within(local).getByRole('menuitem', { name: 'builder · This device' })).toBeTruthy()

    // This device is a backend switch that may install (#102826), so its
    // default pill must not share the home glyph other gateways' defaults use.
    expect(localDevice.querySelector('.codicon-device-desktop')).toBeTruthy()
    expect(localDevice.querySelector('.codicon-home')).toBeNull()

    const gatewayB = gatewayMenuGroup('gateway-b')

    const gatewayBHome = within(gatewayB).getByRole('menuitem', { name: 'Gateway B' })
    expect(gatewayBHome.querySelector('.codicon-home')).toBeTruthy()

    // The active gateway's own rows are unchanged and unqualified.
    expect(screen.getByRole('menuitemradio', { name: 'scout' })).toBeTruthy()
    expect(screen.getByRole('menuitemradio', { name: 'Gateway A' })).toBeTruthy()
  })

  it('marks an unreachable gateway but never hides it', async () => {
    armFleet()
    await renderFleet()
    openRailMenu()

    const gatewayB = gatewayMenuGroup('gateway-b')
    // The menu group carries no data-reachable slot; its header paints the
    // amber dot instead (menu-group.tsx is outside this change).
    expect(gatewayB.querySelector('.bg-ds-warning')).toBeTruthy()
    expect(within(gatewayB).getByRole('menuitem', { name: 'Gateway B' })).toBeTruthy()
  })

  it('re-homes onto the exact (gateway, profile) when an at-rest row is clicked', async () => {
    armFleet()
    await renderFleet()
    openRailMenu()

    let settle: () => void = () => undefined
    selectConnection.mockImplementationOnce(() => new Promise<void>(resolve => (settle = resolve)))

    fireEvent.click(screen.getByRole('menuitem', { name: 'builder · This device' }))

    await act(async () => {
      await Promise.resolve()
    })

    // The menu closes on select, so the busy spinner lives only inside the
    // detached menu; the route is the contract here.
    expect(selectConnection).toHaveBeenCalledWith('local', { profile: 'builder' })
    expect(selectProfile).not.toHaveBeenCalled()

    await act(async () => {
      settle()
      await Promise.resolve()
    })
  })

  it('opens an installed This device with no prompt', async () => {
    armFleet()
    await renderFleet()
    openRailMenu()

    fireEvent.click(
      screen.getByRole('menuitem', {
        name: 'This device (local backend — installs Hermes if missing, otherwise opens a fresh session)'
      })
    )

    await vi.waitFor(() => expect(selectConnection).toHaveBeenCalledWith('local', { profile: 'default' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  // The install gate's "Connect to existing" step must outlive the sidebar
  // picker that opened it: the confirm host and the remote-setup host are
  // shell-level, so a resize that unmounts the picker mid-question still opens
  // the setup flow.
  it('opens connect-to-existing from the shared host after the picker unmounts', async () => {
    armFleet()
    probeLocalBackend.mockResolvedValue({ bootstrapNeeded: true })

    const view = render(
      <>
        <ProfileRail />
        <ConfirmHost />
        <FirstRunRemoteSetupHost />
      </>
    )

    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })
    openRailMenu()

    fireEvent.click(
      screen.getByRole('menuitem', {
        name: 'This device (local backend — installs Hermes if missing, otherwise opens a fresh session)'
      })
    )

    expect(
      await screen.findByText(
        'This will install Hermes locally, then open a fresh session on this computer. Nothing is installed until you confirm.'
      )
    ).toBeTruthy()

    // The sidebar unmounts at the narrow breakpoint; the question and its
    // secondary action stay answerable.
    view.rerender(
      <>
        <ConfirmHost />
        <FirstRunRemoteSetupHost />
      </>
    )

    fireEvent.click(screen.getByRole('button', { name: 'Connect to existing instead' }))

    expect(selectConnection).not.toHaveBeenCalled()
    expect(await screen.findByText('Connect to existing Hermes')).toBeTruthy()
  })

  it('keeps the active gateway click on the plain profile path', async () => {
    armFleet()
    await renderFleet()
    openRailMenu()

    fireEvent.click(screen.getByRole('menuitemradio', { name: 'scout' }))

    expect(selectProfile).toHaveBeenCalledWith('scout')
    expect(selectConnection).not.toHaveBeenCalled()
  })

  it('keeps every group in its slot when a different gateway is active', async () => {
    armFleet()
    activeConnectionId.set('local')
    profiles.set([
      { is_default: true, name: 'default' },
      { is_default: false, name: 'builder' }
    ])
    await renderFleet()
    openRailMenu()

    const groups = Array.from(document.querySelectorAll('[data-slot="profile-dropdown-gateway"]')).map(node =>
      node.getAttribute('data-connection-id')
    )

    expect(groups).toEqual(['gateway-a', 'gateway-b'])
    expect(
      within(gatewayMenuGroup('gateway-a')).getByRole('menuitem', { name: 'scout · Gateway A' })
    ).toBeTruthy()
    expect(screen.getByRole('menuitemradio', { name: 'builder' })).toBeTruthy()
  })

  it('counts the whole fleet toward the condensed threshold and sections the menu by gateway', async () => {
    armFleet()
    profiles.set([
      { is_default: true, name: 'default' },
      ...Array.from({ length: 11 }, (_, index) => ({ is_default: false, name: `p${index + 1}` }))
    ])
    // 11 named on Gateway A + local (default, builder) + gateway-b (default) = 14 > 13.
    const container = await renderFleet()

    expect(screen.getByRole('button', { name: 'Profiles' })).toBeTruthy()
    expect(container.querySelector('[data-slot="profile-rail-rest-square"]')).toBeNull()
  })

  it('keeps the device glyph on the This device row once the rail condenses', async () => {
    armFleet()
    profiles.set([
      { is_default: true, name: 'default' },
      ...Array.from({ length: 11 }, (_, index) => ({ is_default: false, name: `p${index + 1}` }))
    ])
    await renderFleet()

    fireEvent.pointerDown(screen.getByRole('button', { name: 'Profiles' }), { button: 0, ctrlKey: false })

    const localDevice = await screen.findByRole('menuitem', {
      name: 'This device (local backend — installs Hermes if missing, otherwise opens a fresh session)'
    })

    expect(localDevice.querySelector('.codicon-device-desktop')).toBeTruthy()
    expect(localDevice.querySelector('.codicon-home')).toBeNull()

    const gatewayBHome = screen.getByRole('menuitem', { name: 'Gateway B' })
    expect(gatewayBHome.querySelector('.codicon-home')).toBeTruthy()
  })

  // Regression for #106017 / #131632: the condensed menu listed every at-rest gateway's
  // default but dropped the ACTIVE gateway's own — This device's, in the usual
  // case — leaving it reachable only by hotkey.
  it.each(['local', 'gateway-a'])(
    'lists the active gateway default in the condensed menu (%s active)',
    async active => {
      armFleet()
      activeConnectionId.set(active)
      profiles.set([
        { display_name: 'Arya', is_default: true, name: 'default' } as { is_default: boolean; name: string },
        ...Array.from({ length: 11 }, (_, index) => ({ is_default: false, name: `p${index + 1}` }))
      ])
      await renderFleet()

      const trigger = screen.getByRole('button', { name: 'Profiles' })
      expect(trigger.textContent).toContain('Arya')

      fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false })

      const home = await screen.findByRole('menuitemradio', { name: 'Arya' })
      expect(home.querySelector('.codicon-home')).toBeTruthy()
      expect(home.getAttribute('aria-checked')).toBe('true')

      fireEvent.click(home)
      expect(selectProfile).toHaveBeenCalledWith('default')
    }
  )
})

// Every rail layout must keep a pointer door back to the ACTIVE gateway's
// default. Each layout renders that door through its own code path (single-
// gateway pill, fleet home square, condensed menu); the condensed fleet menu
// dropped it (#106017, #131632). A new layout that drops it fails here.
describe('ProfileRail: the active default is always one click away', () => {
  const ARYA = { display_name: 'Arya', is_default: true, name: 'default' } as { is_default: boolean; name: string }

  const named = (count: number) =>
    Array.from({ length: count }, (_, index) => ({ is_default: false, name: `p${index + 1}` }))

  // The rail always condenses now (ALWAYS_CONDENSED), so every layout reaches
  // its active default through the named dropdown; the square-strip layouts
  // stay covered by the dropdown doing so on both single and fleet gateways.
  const layouts = [
    { fleet: false, active: null, count: 2 },
    { fleet: true, active: 'local', count: 11 },
    { fleet: true, active: 'gateway-a', count: 11 }
  ] as const

  const cases = layouts.flatMap(layout => (['named', 'all'] as const).map(from => ({ ...layout, from })))

  it.each(cases)(
    'fleet=$fleet active=$active, from $from',
    async ({ active, count, fleet, from }) => {
      if (fleet) {
        armFleet()
        activeConnectionId.set(active)
      }

      profiles.set([ARYA, ...named(count)])
      activeGatewayProfile.set('p1')
      profileScope.set(from === 'all' ? '*' : 'p1')
      await renderFleet()

      expect(Boolean(screen.queryByRole('button', { name: 'Profiles' })), 'layout under test').toBe(true)

      // A visible control named for the default (home pill)…
      const pill = screen
        .queryAllByRole('button')
        .find(button => /\bArya\b/.test(button.getAttribute('aria-label') ?? ''))

      if (pill) {
        fireEvent.click(pill)
      } else {
        // …or its row in the condensed menu.
        openRailMenu()
        fireEvent.click(await screen.findByRole('menuitemradio', { name: 'Arya' }))
      }

      expect(selectProfile).toHaveBeenCalledWith('default')
      expect(selectConnection).not.toHaveBeenCalled()
    }
  )
})
