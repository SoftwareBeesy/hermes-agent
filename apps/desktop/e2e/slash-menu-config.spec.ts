import * as fs from 'node:fs'
import * as path from 'node:path'

import type { Page } from '@playwright/test'

import { type MockBackendFixture, setupMockBackend, waitForAppReady } from './fixtures'
import { expect, test } from './test'

/**
 * Guard spec for the config-driven desktop slash menu (`desktop.slash_menu`).
 *
 * A bare `/` must render EXACTLY the curated list from the profile config, in
 * file order — no skills, no categorization. Typing a letter keeps the
 * untouched `complete.slash` search path, so an unlisted command still
 * completes and runs. If the menu path leaves the app, this spec goes red.
 */

const MENU: readonly (readonly [string, string])[] = [
  ['/premium', 'Conversa em Sonnet que consulta o Opus só quando você pede'],
  ['/deliberar', 'Debate com réplica e juiz entre os modelos'],
  ['/btw', 'Pergunta rápida sem sair da conversa'],
  ['/stop', 'Para o que o bot está fazendo agora'],
  ['/compress', 'Resume a conversa para gastar menos contexto'],
  ['/new', 'Começa uma conversa nova']
]

const SLASH_MENU_CONFIG = [
  'desktop:',
  '  slash_menu:',
  ...MENU.flatMap(([command, description]) => [
    `    - command: "${command}"`,
    `      description: "${description}"`
  ])
].join('\n')

let fixture: MockBackendFixture | null = null

function composer(page: Page) {
  return page
    .locator('[data-slot="composer-root"] [contenteditable="true"]')
    .filter({ visible: true })
    .first()
}

function openDrawer(page: Page) {
  return page.locator('[data-slot="composer-completion-drawer"]').filter({ visible: true }).first()
}

async function resetComposer(page: Page): Promise<void> {
  const box = composer(page)

  await box.click()
  await page.keyboard.press('Control+a')
  await page.keyboard.press('Backspace')
}

async function typeSlash(page: Page, text: string) {
  await resetComposer(page)
  await composer(page).type(text, { delay: 25 })

  const drawer = openDrawer(page)

  return drawer
}

test.beforeAll(async () => {
  fixture = await setupMockBackend({ extraConfig: SLASH_MENU_CONFIG })

  // Make `/premium` (a menu entry) a real skill so typing it by hand exercises
  // the unchanged `complete.slash` search path instead of only the menu branch.
  const skillDir = path.join(fixture.sandbox.hermesHome, 'skills', 'premium')

  fs.mkdirSync(skillDir, { recursive: true })
  fs.writeFileSync(
    path.join(skillDir, 'SKILL.md'),
    '---\nname: premium\ndescription: Premium test skill.\n---\n\nPremium body.\n',
    'utf8'
  )

  await waitForAppReady(fixture, 120_000)
})

test.afterAll(async () => {
  await fixture?.cleanup()
  fixture = null
})

test('a bare slash renders exactly the configured menu, in order', async () => {
  test.setTimeout(180_000)
  const page = fixture!.page

  const drawer = await typeSlash(page, '/')

  await expect(drawer).toBeVisible({ timeout: 30_000 })
  await expect(drawer.locator('button')).toHaveCount(MENU.length)

  for (const [index, [command, description]] of MENU.entries()) {
    const row = drawer.locator('button').nth(index)

    await expect(row).toContainText(command)
    await expect(row).toContainText(description)
  }

  // One single header, no skills and no section split.
  await expect(drawer.getByText('Comandos', { exact: true })).toHaveCount(1)

  await page.screenshot({ path: test.info().outputPath('menu-lista.png') })
})

test('typing letters keeps the untouched complete.slash search', async () => {
  test.setTimeout(180_000)
  const page = fixture!.page

  // An unlisted command still completes while searching.
  const resumeDrawer = await typeSlash(page, '/res')

  await expect(resumeDrawer).toBeVisible({ timeout: 30_000 })
  await expect(resumeDrawer.locator('button').filter({ hasText: '/resume' }).first()).toBeVisible()

  // A menu command typed by hand reaches the popover through search too.
  const premiumDrawer = await typeSlash(page, '/premium')

  await expect(premiumDrawer).toBeVisible({ timeout: 30_000 })
  await expect(premiumDrawer.locator('button').filter({ hasText: '/premium' }).first()).toBeVisible()
})

test('an unlisted command typed by hand still executes', async () => {
  test.setTimeout(180_000)
  const page = fixture!.page

  await resetComposer(page)
  await composer(page).type('/help', { delay: 25 })
  // Dismiss any completion highlight so Enter submits the raw typed command.
  await page.keyboard.press('Escape')
  await page.keyboard.press('Enter')

  const reply = page
    .locator('[data-slot="aui_thread-viewport"] [data-slot="aui_system-message-root"][data-role="system"]')
    .last()

  await expect(reply).toBeVisible({ timeout: 30_000 })
  // The `/help` label proves dispatch ran; a registry row in the rendered
  // catalog proves its output reached the transcript.
  await expect(reply).toContainText('/help')
  await expect(reply).toContainText('/resume')

  await page.screenshot({ path: test.info().outputPath('help-executado.png') })
})
