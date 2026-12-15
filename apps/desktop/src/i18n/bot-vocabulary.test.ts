// @vitest-environment node
import { describe, expect, it } from 'vitest'

import { BOTS_LOCALES, BOTS_PT_OVERLAY } from '@/plugins/hermes-bots/i18n'
import { KANBAN_LOCALES } from '@/plugins/kanban/i18n'

import { ar, arOverrides } from './ar'
import { applyBotVocabulary, BOT_VOCABULARY, collectAgentNouns } from './bot-vocabulary'
import { TRANSLATIONS } from './catalog'
import { de, deOverrides } from './de'
import { en } from './en'
import { es, esOverrides } from './es'
import { fr, frOverrides } from './fr'
import { ja, jaOverrides } from './ja'
import { ru, ruOverrides } from './ru'
import type { BundledLocale } from './types'
import { zh, zhOverrides } from './zh'
import { zhHant, zhHantOverrides } from './zh-hant'

/** Every string a value renders: strings as-is, functions once per sample. */
function strings(value: unknown, args: unknown[] = ['X', 'Y']): string[] {
  if (typeof value === 'string') {
    return [value]
  }

  if (typeof value === 'function') {
    return [(value as (...a: unknown[]) => string)(...args)]
  }

  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return Object.values(value).flatMap(child => strings(child, args))
  }

  return []
}

/** Every leaf key path of a nested translation object (`a.b.c`). */
function leafPaths(value: unknown, prefix = ''): string[] {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return Object.entries(value).flatMap(([key, child]) => leafPaths(child, prefix ? `${prefix}.${key}` : key))
  }

  return prefix ? [prefix] : []
}

/** `a.b.c` reader for the nested translation shapes the guard walks. */
function read(root: unknown, path: string): unknown {
  return path.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], root)
}

const loanword: Record<string, RegExp> = {
  de: /bot/i,
  es: /bot/i,
  fr: /bot/i,
  ja: /ボット/,
  zh: /bot/i,
  'zh-hant': /bot/i,
  ru: /бот/i,
  ar: /بوت/
}

const agentNoun: Record<string, RegExp> = {
  de: /Agent|Akteur/i,
  es: /agente/i,
  fr: /agent/i,
  ja: /エージェント/,
  zh: /智能体|代理/,
  'zh-hant': /智能体|代理/,
  ru: /агент/i,
  ar: /وكيل|وكلاء/
}

/** Keys each locale overrides today; the overlay must not invent new ones. */
const overrides = {
  de,
  es,
  fr,
  ja,
  zh,
  'zh-hant': zhHant,
  ru,
  ar
} as const

/** The locale's own override layer (before English is merged in) — a key that
 *  only exists here is truly localized; one inherited from English is not. */
const rawOverrides = {
  de: deOverrides,
  es: esOverrides,
  fr: frOverrides,
  ja: jaOverrides,
  zh: zhOverrides,
  'zh-hant': zhHantOverrides,
  ru: ruOverrides,
  ar: arOverrides
} as const

const paths = [
  'settings.plugins.installModal.desktopOnlyNote',
  'settings.plugins.installModal.enableAgent',
  'settings.vault.addDescription',
  'settings.vault.sources.lockedDesc',
  'settings.gateway.cloudDesc',
  'settings.gateway.cloudNeedsSignIn',
  'settings.gateway.cloudAgentsTitle',
  'settings.gateway.cloudLoadingAgents',
  'settings.gateway.cloudDiscoverFailed',
  'settings.gateway.cloudConnectFailed',
  'settings.toolsets.browserRealProfile.prompt.body',
  'skills.lockHint',
  'skills.unlockedHint',
  'skills.plugins.pageBlurb',
  'skills.plugins.empty',
  'skills.plugins.loadFailed',
  'agents.close',
  'agents.emptyDesc',
  'agents.agentsCount',
  'commandCenter.maintenance.curatorDesc',
  'messaging.relayLink.managedIntro',
  'webhooks.fieldPromptPlaceholder',
  'profiles.displayNameTitle',
  'composer.switchingProfileSlow',
  'composer.commandDescs./retry',
  'composer.commandDescs./agents',
  'composer.commandDescs./browser',
  'tips.items.messaging.text'
] as const

const readPath = (root: unknown, path: string): unknown =>
  path.startsWith('composer.commandDescs./')
    ? (read(root, 'composer.commandDescs') as Record<string, unknown> | undefined)?.[path.slice('composer.commandDescs.'.length)]
    : read(root, path)

describe('bot vocabulary overlay', () => {
  it.each(Object.keys(BOT_VOCABULARY) as Exclude<BundledLocale, 'en'>[])(
    '%s overrides speak its own bot loanword and no agent noun',
    locale => {
      for (const value of strings(BOT_VOCABULARY[locale])) {
        expect(value).toMatch(loanword[locale])
        expect(value).not.toMatch(agentNoun[locale])
        expect(value).not.toMatch(/\bagents?\b/i)
      }
    }
  )

  it.each(Object.keys(overrides) as Exclude<BundledLocale, 'en'>[])(
    '%s only overrides keys its catalog already owns',
    locale => {
      const raw = rawOverrides[locale] as unknown

      for (const path of paths) {
        const overlaid = readPath(BOT_VOCABULARY[locale], path)

        if (overlaid === undefined) {
          continue
        }

        const source = readPath(raw, path)

        expect(source, `${locale}: ${path} must already be localized`).not.toBeUndefined()
        expect(overlaid, `${locale}: ${path} must actually change the locale value`).not.toBe(source)
      }
    }
  )

  it('leaves every non-overlaid key on the merged locale catalog', () => {
    const untouched = applyBotVocabulary('de', de)

    expect(untouched.settings.gateway.cloudSignInTitle).toBe(de.settings.gateway.cloudSignInTitle)
    expect(untouched.settings.plugins.installModal.desktopOnlyNote).toMatch(/Bot/)
  })

  it.each(Object.keys(overrides) as Exclude<BundledLocale, 'en'>[])(
    'resolved %s catalog carries the bot loanword on every overlaid key',
    locale => {
      for (const path of paths) {
        if (readPath(BOT_VOCABULARY[locale], path) === undefined) {
          continue
        }

        for (const value of strings(readPath(TRANSLATIONS[locale], path))) {
          expect(value).toMatch(loanword[locale])
          expect(value).not.toMatch(agentNoun[locale])
        }
      }
    }
  )

  it.each(Object.keys(overrides) as BundledLocale[])('%s keeps an inherited key inherited', locale => {
    if (locale === 'en') {
      return
    }

    const inherited = 'settings.plugins.installModal.enableAgent'

    if (readPath(BOT_VOCABULARY[locale], inherited) !== undefined) {
      return
    }

    expect(readPath(TRANSLATIONS[locale], inherited)).toBe(readPath(overrides[locale as Exclude<BundledLocale, 'en'>], inherited))
  })

  it('collectAgentNouns accuses agent nouns and accepts bot nouns', () => {
    expect(collectAgentNouns('de', 'Agenten öffnen')).not.toHaveLength(0)
    expect(collectAgentNouns('zh', '開く 智能体')).not.toHaveLength(0)
    expect(collectAgentNouns('ru', 'Открыть агенты')).not.toHaveLength(0)
    expect(collectAgentNouns('ar', 'فتح الوكلاء')).not.toHaveLength(0)

    expect(collectAgentNouns('de', 'Bots öffnen')).toHaveLength(0)
    expect(collectAgentNouns('ja', 'Bot を開く')).toHaveLength(0)
    expect(collectAgentNouns('ru', 'Открыть боты')).toHaveLength(0)
    expect(collectAgentNouns('ar', 'فتح البوتات')).toHaveLength(0)
  })
})

describe('English bot-facing copy', () => {
  it('carries no agent noun in any of the migrated keys', () => {
    for (const path of paths) {
      for (const value of strings(readPath(en, path))) {
        expect(value).not.toMatch(/\bagents?\b/i)
      }
    }
  })
})

describe('hermes-bots EN bundle', () => {
  it('carries no Portuguese leftover label', () => {
    const enBots = (BOTS_LOCALES as Record<string, unknown>).en

    for (const value of strings(enBots)) {
      expect(value).not.toMatch(/suíte/i)
      expect(value).not.toMatch(/[ãõçáéíóúâêô]/i)
    }

    expect(read(enBots, 'sections.unassigned')).toBe('No suite')
    expect(read(enBots, 'bot.chatEmpty')).toBe('Say something to get started')
  })

  it('has a pt-BR overlay that translates every leaf instead of copying EN', () => {
    const enBots = (BOTS_LOCALES as Record<string, unknown>).en
    const ptOverlay = (BOTS_PT_OVERLAY as Record<string, unknown>).pt

    expect(leafPaths(ptOverlay)).not.toHaveLength(0)

    for (const path of leafPaths(ptOverlay)) {
      expect(read(ptOverlay, path), `pt overlay ${path} must translate, not copy EN`).not.toBe(read(enBots, path))
    }
  })
})

describe('kanban bundles', () => {
  it.each(Object.keys(KANBAN_LOCALES))('%s bundles carry no agent noun', locale => {
    for (const value of strings(KANBAN_LOCALES[locale])) {
      expect(`${locale}: ${value}`).not.toMatch(/\bagents?\b/i)
      expect(`${locale}: ${value}`).not.toMatch(/エージェント|智能体|代理/)
    }
  })
})
