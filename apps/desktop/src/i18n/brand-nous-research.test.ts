// @vitest-environment node
import { readFileSync } from 'node:fs'

import { describe, expect, it } from 'vitest'

import { TRANSLATIONS } from './catalog'
import type { BundledLocale } from './types'

type Leaf = { path: string; value: unknown }

function leaves(value: unknown, path = ''): Leaf[] {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return Object.entries(value).flatMap(([key, child]) => leaves(child, path ? `${path}.${key}` : key))
  }

  return [{ path, value }]
}

describe('brand: no "Nous Research" in shipped UI copy', () => {
  it.each(Object.keys(TRANSLATIONS) as BundledLocale[])('%s catalogs carry no "Nous Research" leaf', locale => {
    for (const leaf of leaves(TRANSLATIONS[locale])) {
      if (typeof leaf.value !== 'string') {
        continue
      }

      expect(`${locale}.${leaf.path} → ${leaf.value}`).not.toMatch(/Nous Research/i)
    }
  })

  it('names Beesy in the plugin tier blurbs and the install modal', () => {
    expect(TRANSLATIONS.en.catalog.tiers.official.blurb).toContain('Beesy')
    expect(TRANSLATIONS.en.catalog.tiers.verified.blurb).toContain('Beesy')
    expect(TRANSLATIONS.en.settings.plugins.installModal.reviewedByNous).toContain('Beesy')
  })

  it('keeps every About-panel copyright literal on Beesy', () => {
    const main = readFileSync(new URL('../../electron/main.ts', import.meta.url), 'utf8')
    const copyrights = [...main.matchAll(/copyright:\s*'([^']*)'/g)].map(match => match[1])

    expect(copyrights.length).toBeGreaterThan(0)

    for (const copyright of copyrights) {
      expect(copyright).not.toMatch(/Nous/i)
      expect(copyright).toMatch(/^Copyright © \d{4} Beesy$/)
    }
  })
})
