/**
 * BBTUI1 evidence shots: the bee.bot brand header and the bot roster with
 * status dots instead of per-bot faces. Written straight into the receipt
 * folder so before/after review does not depend on CI artifacts.
 *
 * Real dev Electron + a pre-warmed `hermes gateway` + mock provider. Run with
 * `BBTUI1_FLEET=base` against the base worktree to capture the "before" shots.
 */

import { spawnSync } from 'node:child_process'
import * as fs from 'node:fs'
import * as path from 'node:path'

import { startMockServer } from '../../../tests-js/scripts/mock-server'
import { writeEnvFile, writeMockProviderConfig } from '../../../tests-js/scripts/mock-provider-config'

import {
  type MockBackendFixture,
  buildAppEnv,
  createSandbox,
  launchDesktop,
} from './fixtures'
import { expect, test } from './test'

const DESKTOP_ROOT = path.resolve(import.meta.dirname, '..')
const REPO_ROOT = path.resolve(DESKTOP_ROOT, '..', '..')
const OUT_DIR = path.resolve(REPO_ROOT, 'docs', 'beesy', 'recibos', 'BBTUI1')
const WINDOW_WIDTH = 1220
const WINDOW_HEIGHT = 800
const BASE_FLEET = process.env.BBTUI1_FLEET === 'base'

// The source backend needs a Hermes interpreter carrying the runtime deps;
// this spec is evidence-only and skips where none is provisioned.
const PYTHON = process.env.HERMES_E2E_PYTHON ?? process.env.HERMES_DESKTOP_PYTHON ?? path.join(REPO_ROOT, '.venv', 'bin', 'python')

const BOTS = [
  ['revisor-framework-v5', 'Revisor Framework V5'],
  ['implementer-deepseek', 'Implementer Deepseek'],
  ['analista-de-conteudo', 'Analista de Conteudo'],
  ['devops-guardiao', 'Devops Guardiao'],
  ['qa-orquestrador', 'Qa Orquestrador'],
  ['designer-sistema', 'Designer Sistema'],
] as const


function seedProfiles(hermesHome: string, bots: ReadonlyArray<readonly [string, string]>): void {
  for (const [name, displayName] of bots) {
    const dir = path.join(hermesHome, 'profiles', name)

    fs.mkdirSync(dir, { recursive: true })
    fs.writeFileSync(path.join(dir, 'config.yaml'), '')
    fs.writeFileSync(path.join(dir, 'profile.yaml'), `display_name: ${displayName}\n`)
  }
}

/**
 * The boot gate keeps CONNECTING over the shell while it decides onboarding
 * (and offers "continue without setup" when the first run outlasts its
 * budget). Clear it before any pointer action so the shot never catches it.
 */
async function clearBootGate(page: MockBackendFixture['page']): Promise<void> {
  const gate = page.locator('[data-glass-opaque]').first()

  for (let i = 0; i < 120; i += 1) {
    if (!(await gate.isVisible().catch(() => false))) {
      return
    }

    const button = gate.locator('button')

    if (await button.count()) {
      await button.first().click({ timeout: 5_000 }).catch(() => undefined)
    } else {
      await page.keyboard.press('Escape')
    }

    await page.waitForTimeout(500)
  }
}

async function dismissSurvey(page: MockBackendFixture['page']): Promise<void> {
  const noThanks = page.getByRole('button', { name: 'No thanks' })

  if (await noThanks.isVisible().catch(() => false)) {
    await noThanks.click()
  }
}

async function shoot(app: MockBackendFixture['app'], page: MockBackendFixture['page'], file: string): Promise<void> {
  await app.evaluate(({ BrowserWindow }, { width, height }) => {
    const win = BrowserWindow.getAllWindows()[0]

    if (win) {
      win.unmaximize()
      win.setMinimumSize(width, height)
      win.setSize(width, height, false)
      win.setBounds({ x: 0, y: 0, width, height })
    }
  }, { width: WINDOW_WIDTH, height: WINDOW_HEIGHT })
  await page.waitForTimeout(500)
  fs.mkdirSync(OUT_DIR, { recursive: true })
  await page.screenshot({ path: path.join(OUT_DIR, file), animations: 'disabled', caret: 'hide' })
}

/** Expose the shell for a fixed window size, preview path only. */
async function expectNoHermesWord(page: MockBackendFixture['page']): Promise<void> {
  const text = await page.evaluate(() => document.body.innerText)
  const seen = text.match(/\bHermes\b/gi) ?? []

  expect(seen, `shell/roster innerText leaked Hermes: ${text.slice(0, 400)}`).toHaveLength(0)
}

test('captures the bee.bot brand and the roster without faces', async () => {
  test.skip(!fs.existsSync(PYTHON), `no Hermes Python interpreter at ${PYTHON}`)
  test.setTimeout(900_000)
  const mock = await startMockServer()
  const sandbox = createSandbox(BASE_FLEET ? 'brandshot-base' : 'brandshot')
  writeMockProviderConfig(sandbox.hermesHome, mock.url)
  writeEnvFile(sandbox.hermesHome, 'e2e-mock-key', mock.url)
  seedProfiles(sandbox.hermesHome, BOTS)

  // A cold gateway boot on a loaded host can take minutes: opening the launch
  // profile's state.db alone took ~108s here. Pre-warm it before Electron, so
  // Desktop's own 60s `gateway ensure` attaches to a ready owner instead of
  // hitting its deadline while the schema is still being built.
  const prewarm = spawnSync(PYTHON, ['-m', 'hermes_cli.main', 'gateway', 'ensure', '--json', '--timeout', '600'], {
    cwd: REPO_ROOT,
    env: buildAppEnv(sandbox, { HERMES_DESKTOP_PYTHON: PYTHON, PYTHONPATH: REPO_ROOT }),
    encoding: 'utf8',
    timeout: 660_000,
  })

  if (prewarm.status !== 0) {
    console.warn(`gateway pre-warm exit=${prewarm.status} signal=${prewarm.signal} ${prewarm.stdout ?? ''} ${prewarm.stderr ?? ''}`)
  }

  const { app, page } = await launchDesktop(buildAppEnv(sandbox, { HERMES_DESKTOP_PYTHON: PYTHON, PYTHONPATH: REPO_ROOT }))
  const prefix = BASE_FLEET ? '00-antes-lista' : ''

  try {
    if (!BASE_FLEET) {
      // The brand header only exists after this delivery.
      await page.locator('.portal-sidebar-brand-text').waitFor({ state: 'visible', timeout: 240_000 })
    }

    // Seeded agents make the rename splash eligible, so dismiss it before it
    // covers the header.
    await page.keyboard.press('Escape')

    const rows = page.locator('.portal-agent-chat')
    const revisor = rows.filter({ hasText: 'Revisor Framework V5' })
    // The default agent's chat is local, so it opens without a secondary profile round-trip.
    const opener = rows.filter({ hasText: 'bee.bot' }).first()

    await expect(revisor, 'the seeded roster lists the longest bot name in full').toBeVisible({ timeout: 180_000 })
    expect(await rows.count()).toBeGreaterThanOrEqual(BOTS.length + 1)
    await clearBootGate(page)
    await dismissSurvey(page)
    await page.waitForTimeout(1_000)

    if (!BASE_FLEET) {
      await expectNoHermesWord(page)
    }

    await test.step('roster: dot + full name, brand header (light)', async () => {
      await shoot(app, page, `${prefix}${prefix ? '-claro' : '01-lista-claro'}.png`)
    })

    await test.step('roster: same rows in dark mode', async () => {
      await page.emulateMedia({ colorScheme: 'dark' })
      await expect(page.locator('html.dark')).toHaveCount(1)
      await page.waitForTimeout(1_000)
      await shoot(app, page, `${prefix}${prefix ? '-escuro' : '02-lista-escuro'}.png`)
    })

    await page.emulateMedia({ colorScheme: 'light' })

    if (!BASE_FLEET) {
      await test.step('open conversation: roster rows stay, avatar lives in the header', async () => {
        await clearBootGate(page)
        await opener.click()
        await expect(page.locator('.portal-agent-chat[aria-current="page"]')).toBeVisible({ timeout: 90_000 })
        await shoot(app, page, '03-conversa-aberta.png')
      })
    }

  } finally {
    await app.close().catch(() => undefined)
    await mock.close()
    sandbox.cleanup()
  }
})
