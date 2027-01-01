/**
 * C6 core: the config-driven desktop slash menu (`desktop.slash_menu`).
 *
 * A bare `/` renders EXACTLY the curated list from the profile config, in file
 * order (description included), under one header — no skills, no
 * categorization — minus rows whose command this profile does not have. Typing
 * a letter keeps the untouched `complete.slash` search path, so an unlisted
 * command still completes and runs. Real Electron + real `hermes serve`; the
 * menu comes from the sandbox `config.yaml`.
 */

import { expect, type Page, test } from '@playwright/test'

import {
  composer,
  coreAppEnv,
  createCoreSandbox,
  launchCoreApp,
  waitForInteractive,
  writeProviderHome
} from './harness'
import { startScriptedProvider } from './provider'

// The four commands every desktop profile has out of the box. A curated menu
// naming them is portable; the skills a menu might also name (`/premium`,
// `/deliberar`) are not, which is exactly what the availability filter is about.
const MENU: readonly (readonly [string, string])[] = [
  ['/btw', 'Pergunta rápida sem sair da conversa'],
  ['/stop', 'Para o que o bot está fazendo agora'],
  ['/compress', 'Resume a conversa para gastar menos contexto'],
  ['/new', 'Começa uma conversa nova']
]

function slashMenuConfig(menu: readonly (readonly [string, string])[]): string {
  return [
    'desktop:',
    '  slash_menu:',
    ...menu.flatMap(([command, description]) => [
      `    - command: "${command}"`,
      `      description: "${description}"`
    ])
  ].join('\n')
}

const SLASH_MENU_CONFIG = slashMenuConfig(MENU)

function drawer(page: Page) {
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
  await composer(page).pressSequentially(text)

  return drawer(page)
}

test('a bare slash renders exactly the configured menu, and typed commands still run', async () => {
  const provider = await startScriptedProvider()
  const sandbox = createCoreSandbox('slash-menu')
  writeProviderHome(sandbox.hermesHome, provider.url, SLASH_MENU_CONFIG)
  const { app, page } = await launchCoreApp(coreAppEnv(sandbox))

  try {
    await waitForInteractive(app, page)

    await test.step('bare slash: exactly the config rows, in file order', async () => {
      const menu = await typeSlash(page, '/')

      await expect(menu).toBeVisible({ timeout: 30_000 })
      await expect(menu.locator('button')).toHaveCount(MENU.length)

      for (const [index, [command, description]] of MENU.entries()) {
        const row = menu.locator('button').nth(index)

        await expect(row).toContainText(command)
        await expect(row).toContainText(description)
      }

      // One single header, no skills and no section split.
      await expect(menu.getByText('Commands', { exact: true })).toHaveCount(1)

      // Prova pedida no card; não é baseline — anexo de diagnóstico que viaja
      // no ZIP de artefatos do job e nunca falha por diferença de pixel.
      await test.info().attach('menu-lista', {
        body: await page.screenshot(),
        contentType: 'image/png'
      })
    })

    await test.step('typing letters keeps the untouched complete.slash search', async () => {
      // An unlisted command still completes while searching.
      const menu = await typeSlash(page, '/res')

      await expect(menu).toBeVisible({ timeout: 30_000 })
      await expect(menu.locator('button').filter({ hasText: '/resume' }).first()).toBeVisible()
    })

    await test.step('an unlisted command typed by hand still executes', async () => {
      await resetComposer(page)
      await composer(page).pressSequentially('/help')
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
    })
  } finally {
    await app.close().catch(() => undefined)
    await provider.close()
    sandbox.cleanup()
  }
})

test('a curated row for a command this profile lacks is not offered', async () => {
  const provider = await startScriptedProvider()
  const sandbox = createCoreSandbox('slash-menu-missing')
  // `/premium` is a skill a stock profile does not have: keeping it in the menu
  // would offer a command that dead-ends. The four natives must survive intact.
  writeProviderHome(
    sandbox.hermesHome,
    provider.url,
    slashMenuConfig([['/premium', 'Conversa em Sonnet que consulta o Opus só quando você pede'], ...MENU])
  )
  const { app, page } = await launchCoreApp(coreAppEnv(sandbox))

  try {
    await waitForInteractive(app, page)

    const menu = await typeSlash(page, '/')

    await expect(menu).toBeVisible({ timeout: 30_000 })
    await expect(menu.locator('button')).toHaveCount(MENU.length)
    await expect(menu).not.toContainText('/premium')

    for (const [index, [command, description]] of MENU.entries()) {
      const row = menu.locator('button').nth(index)

      await expect(row).toContainText(command)
      await expect(row).toContainText(description)
    }

    await expect(menu.getByText('Commands', { exact: true })).toHaveCount(1)
  } finally {
    await app.close().catch(() => undefined)
    await provider.close()
    sandbox.cleanup()
  }
})
