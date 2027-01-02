// @vitest-environment node
import { describe, expect, it } from 'vitest'

import { BOTS_LOCALES, BOTS_PT_OVERLAY } from '@/plugins/hermes-bots/i18n'
import { KANBAN_LOCALES } from '@/plugins/kanban/i18n'

import { ar, arOverrides } from './ar'
import { applyBotVocabulary, BOT_VOCABULARY, collectAgentNouns } from './bot-vocabulary'
import { TRANSLATIONS } from './catalog'
import { de, deOverrides } from './de'
import { en } from './en'
import { enCatalog } from './en_catalog'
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

  return []
}

/** Every leaf of a translation object as its key array, so literal dotted keys
 *  (`keybinds.actions['nav.agents']`, `fieldDescriptions['browser.useRealProfile']`)
 *  survive the walk. A dotted string path would silently miss them. */
function leafEntries(value: unknown, keys: string[] = []): { keys: string[]; value: unknown }[] {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return Object.entries(value).flatMap(([key, child]) => leafEntries(child, [...keys, key]))
  }

  return keys.length ? [{ keys, value }] : []
}

/** Read a nested translation by the same key array `leafEntries` produced. */
function readKeys(root: unknown, keys: string[]): unknown {
  return keys.reduce<unknown>((node, key) => (node as Record<string, unknown> | undefined)?.[key], root)
}

/** Human-readable path for failures; keys holding a literal dot are quoted. */
function formatPath(keys: string[]): string {
  return keys.map(key => (/^[\w$/]+$/.test(key) ? key : JSON.stringify(key))).join('.')
}

const pathKey = (keys: string[]) => keys.join('\u0000')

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

const BUNDLED: Exclude<BundledLocale, 'en'>[] = ['de', 'es', 'fr', 'ja', 'zh', 'zh-hant', 'ru', 'ar']
const ALL: BundledLocale[] = ['en', ...BUNDLED]

/** Resolved catalogs under the vocabulary guard (`TRANSLATIONS` already has the
 *  overlay applied; the raw imports above are only the locales' own layers). */
const resolved = TRANSLATIONS

/** The locale catalog before the overlay: English merged with the locale's own
 *  layer. Used to prove an overlay key that is absent stays inherited. */
const baseLocale = {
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

/** Bot-facing English paths that legitimately mention an agent noun. Each entry
 *  is an adjudicated exception (REVISAO §4), never a way to silence drift: the
 *  scan fails if a listed path stops violating (stale keep) and if a path that is
 *  not listed violates. Keys are arrays so literal dotted keys stay exact.
 *  Do not add a path without a reason that names why its noun is not the worker. */
const KEEPS: { keys: string[]; reason: string }[] = [
  {
    keys: ['messaging', 'relayLink', 'intro'],
    reason: 'Team Gateway intro says "the shared bee.bot bot", then "your agent".'
  },
  {
    keys: ['messaging', 'relayLink', 'linked'],
    reason: '"Message the bot to talk to your agent" — the linked account\'s owner.'
  },
  {
    keys: ['settings', 'backup', 'intro'],
    reason: 'Backup copy: "this agent" is the user\'s own profile carried to a bee.bot Cloud agent.'
  },
  {
    keys: ['settings', 'backup', 'transferHelp'],
    reason: 'Backup copy: the bee.bot Cloud agent is the transfer destination.'
  },
  {
    keys: ['settings', 'connections', 'cloudAddHint'],
    reason: 'Cloud sign-in "discovers your agents" — registered instances, not delegated workers.'
  },
  {
    keys: ['settings', 'connections', 'headersDesc'],
    reason: 'Network access proxies (`代理`) — not the agent noun.'
  },
  {
    keys: ['settings', 'fieldDescriptions', 'browser.useRealProfile'],
    reason: 'The "agent opens a local real-profile session" — the runtime, not a roster bot.'
  },
  {
    keys: ['settings', 'gateway', 'intro'],
    reason: 'Gateway connections prose; the locale word is proxy-like, not a worker.'
  },
  {
    keys: ['settings', 'gateway', 'sshErrAuth'],
    reason: '`ssh-agent` is the SSH key program.'
  },
  {
    keys: ['settings', 'gateway', 'sshErrNotInstalled'],
    reason: 'The install URL `hermes-agent.nousresearch.com` contains "agent".'
  },
  {
    keys: ['settings', 'model', 'subagents', 'routing', 'blockedDetail'],
    reason: '`subagent` describes delegation routing, not the bot noun.'
  },
  {
    keys: ['settings', 'model', 'subagents', 'routing', 'blockedNotLoaded'],
    reason: '`Subagents` is the Advanced Delegation model name.'
  },
  {
    keys: ['settings', 'uninstallSection', 'options', 'full', 'consequence'],
    reason: 'Uninstall removes "the bee.bot agent" runtime component.'
  },
  {
    keys: ['settings', 'uninstallSection', 'options', 'gui', 'description'],
    reason: 'Uninstall keeps "the bee.bot agent" runtime component.'
  },
  {
    keys: ['settings', 'uninstallSection', 'options', 'lite', 'consequence'],
    reason: 'Uninstall removes "the bee.bot agent" runtime component.'
  },
  {
    keys: ['settings', 'uninstallSection', 'options', 'lite', 'description'],
    reason: 'Uninstall keeps "the bee.bot agent" runtime component.'
  }
]

const KEEPS_BY_PATH = new Map(KEEPS.map(keep => [pathKey(keep.keys), keep]))

/** English keys that carry the product's bot wording and are asserted against
 *  English regressions even though a broken string would stop matching `\bbot\b`. */
const EN_BOT_PATHS = [
  'settings.pluginPages.agentSettings',
  'settings.plugins.installModal.agentLabel',
  'settings.plugins.installModal.agentSuccess',
  'settings.plugins.installModal.agentFailed',
  'skills.plugins.agentTitle',
  'skills.plugins.agentBlurb',
  'agents.moreAgents',
  'agents.close',
  'agents.emptyDesc',
  'settings.plugins.installModal.enableAgent',
  'settings.gateway.cloudAgentsTitle',
  'skills.plugins.pageBlurb',
  'skills.plugins.empty',
  'skills.plugins.loadFailed',
  'composer.commandDescs./agents'
] as const

const readEn = (path: (typeof EN_BOT_PATHS)[number]): unknown =>
  path.startsWith('composer.commandDescs./')
    ? (en.composer.commandDescs as Record<string, unknown>)[path.slice('composer.commandDescs.'.length)]
    : readKeys(en, path.split('.'))

describe('bot vocabulary overlay', () => {
  it.each(BUNDLED)('%s overrides speak its own bot loanword and no agent noun', locale => {
    for (const { value } of leafEntries(BOT_VOCABULARY[locale])) {
      for (const text of strings(value)) {
        expect(text).toMatch(loanword[locale])
        expect(collectAgentNouns(locale, text)).toHaveLength(0)
        expect(text).not.toMatch(/\bagents?\b/i)
      }
    }
  })

  it.each(BUNDLED)('%s only overrides keys its catalog already owns', locale => {
    const raw = rawOverrides[locale] as unknown

    for (const { keys, value } of leafEntries(BOT_VOCABULARY[locale])) {
      const source = readKeys(raw, keys)

      expect(source, `${locale}: ${formatPath(keys)} must already be localized`).not.toBeUndefined()
      expect(value, `${locale}: ${formatPath(keys)} must actually change the locale value`).not.toBe(source)
    }
  })

  it('leaves every non-overlaid key on the merged locale catalog', () => {
    const untouched = applyBotVocabulary('de', de)

    expect(untouched.settings.gateway.cloudSignInTitle).toBe(de.settings.gateway.cloudSignInTitle)
    expect(untouched.settings.plugins.installModal.desktopOnlyNote).toMatch(/Bot/)
  })

  it.each(BUNDLED)('resolved %s catalog carries the bot loanword on every overlaid key', locale => {
    for (const { keys } of leafEntries(BOT_VOCABULARY[locale])) {
      for (const value of strings(readKeys(resolved[locale], keys))) {
        expect(value).toMatch(loanword[locale])
        expect(collectAgentNouns(locale, value)).toHaveLength(0)
      }
    }
  })

  it.each(ALL)('%s keeps an inherited key inherited', locale => {
    if (locale === 'en') {
      return
    }

    const inherited = ['settings', 'plugins', 'installModal', 'enableAgent']

    if (readKeys(BOT_VOCABULARY[locale], inherited) !== undefined) {
      return
    }

    expect(readKeys(resolved[locale], inherited)).toBe(readKeys(baseLocale[locale], inherited))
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

describe('resolved catalogs scan', () => {
  it('carries no agent noun on any bot-facing English path', () => {
    const usedKeeps = new Set<string>()
    const violations: string[] = []

    for (const { keys, value } of leafEntries(en)) {
      if (!strings(value).some(text => /\bbots?\b/i.test(text))) {
        continue
      }

      for (const locale of ALL) {
        const kept = KEEPS_BY_PATH.get(pathKey(keys))

        for (const text of strings(readKeys(resolved[locale], keys))) {
          if (collectAgentNouns(locale, text).length === 0) {
            continue
          }

          if (kept) {
            usedKeeps.add(pathKey(keys))
          } else {
            violations.push(`${locale} · ${formatPath(keys)}: ${text}`)
          }
        }
      }
    }

    expect(violations, violations.join('\n')).toEqual([])

    const stale = KEEPS.filter(keep => !usedKeeps.has(pathKey(keep.keys))).map(keep => formatPath(keep.keys))
    expect(stale, `stale KEEPS entries: ${stale.join(', ')}`).toEqual([])
  })
})

describe('English bot-facing copy', () => {
  it.each(EN_BOT_PATHS)('%s names bots, never an agent', path => {
    for (const value of strings(readEn(path))) {
      expect(value).toMatch(/\bbots?\b/i)
      expect(value).not.toMatch(/\bagents?\b/i)
    }
  })

  it('calls the catalog connect blurb bots', () => {
    expect(enCatalog.toolsets.themes.connect.blurb).toMatch(/\bbots?\b/i)
    expect(enCatalog.toolsets.themes.connect.blurb).not.toMatch(/\bagents?\b/i)
  })
})

describe('hermes-bots bundles', () => {
  it('carries no Portuguese leftover label in the EN bundle', () => {
    const enBots = (BOTS_LOCALES as Record<string, unknown>).en

    for (const { value } of leafEntries(enBots)) {
      for (const text of strings(value)) {
        expect(text).not.toMatch(/suíte/i)
        expect(text).not.toMatch(/[ãõçáéíóúâêô]/i)
      }
    }

    expect(readKeys(enBots, ['sections', 'unassigned'])).toBe('No suite')
    expect(readKeys(enBots, ['bot', 'chatEmpty'])).toBe('Say something to get started')
  })

  it('keeps the Japanese/Chinese bundles in bot vocabulary', () => {
    for (const locale of ['ja', 'zh', 'zh-hant']) {
      const bundle = (BOTS_LOCALES as Record<string, unknown>)[locale]

      for (const { keys, value } of leafEntries(bundle)) {
        for (const text of strings(value)) {
          expect(`${locale} ${formatPath(keys)}: ${text}`).not.toMatch(
            /エージェント|智能体|智慧代理|agent-messaging/
          )
        }
      }
    }
  })

  it('has a pt-BR overlay that translates every leaf instead of copying EN', () => {
    const enBots = (BOTS_LOCALES as Record<string, unknown>).en
    const ptOverlay = (BOTS_PT_OVERLAY as Record<string, unknown>).pt

    const leaves = leafEntries(ptOverlay)
    expect(leaves).not.toHaveLength(0)

    for (const { keys } of leaves) {
      expect(readKeys(ptOverlay, keys), `pt overlay ${formatPath(keys)} must translate, not copy EN`).not.toBe(
        readKeys(enBots, keys)
      )
    }
  })
})

describe('kanban bundles', () => {
  it.each(Object.keys(KANBAN_LOCALES))('%s bundles carry no agent noun', locale => {
    for (const { value } of leafEntries(KANBAN_LOCALES[locale])) {
      for (const text of strings(value)) {
        expect(`${locale}: ${text}`).not.toMatch(/\bagents?\b/i)
        expect(`${locale}: ${text}`).not.toMatch(/エージェント|智能体|代理/)
      }
    }
  })
})
