/**
 * "Fora da suíte": o servidor grava `sectionAuto` da pasta que o Escopo do SOUL gerou.
 * Quando o `sectionId` atual não é o id correspondente, a pasta foi escolhida à mão e o
 * roster marca o bot — sem sobrescrever nada.
 */

import { describe, expect, it, vi } from 'vitest'

vi.mock('./data', () => ({
  $botMeta: { get: () => ({}), set: () => undefined, listen: () => undefined },
  saveBotMeta: vi.fn()
}))

vi.mock('./routing', () => ({
  botRosterMeta: (bot: unknown, meta: unknown) => meta
}))

vi.mock('./shared', () => ({
  getPluginCtx: () => null
}))

import { outsideSuite, sectionForAutoKey } from './user-sections'

describe('sectionForAutoKey', () => {
  it('uses the canonical suite label and fixed id', () => {
    expect(sectionForAutoKey('suite:atende-paco')).toEqual({ id: 'suite-atende-paco', name: 'Atende Paco' })
    expect(sectionForAutoKey('suite:beesy')).toEqual({ id: 'suite-beesy', name: 'bee.fabric' })
  })

  it('titles unknown suites word by word', () => {
    expect(sectionForAutoKey('suite:nova suite')).toEqual({ id: 'suite-nova-suite', name: 'Nova Suite' })
  })

  it('takes the repo name and slug', () => {
    expect(sectionForAutoKey('repo:SoftwareBeesy/beesy-bee')).toEqual({
      id: 'repo-beesy-bee',
      name: 'beesy-bee'
    })
  })
})

describe('outsideSuite', () => {
  it('is silent without a scope key', () => {
    expect(outsideSuite({ sectionId: 'suite-atende-paco' })).toBeNull()
    expect(outsideSuite({ sectionAuto: null })).toBeNull()
  })

  it('is silent when the folder is the one the scope produced', () => {
    expect(outsideSuite({ sectionAuto: 'suite:atende-paco', sectionId: 'suite-atende-paco' })).toBeNull()
    expect(outsideSuite({ sectionAuto: 'repo:SoftwareBeesy/beesy-bee', sectionId: 'repo-beesy-bee' })).toBeNull()
  })

  it('names the expected folder when the bot was filed by hand', () => {
    expect(outsideSuite({ sectionAuto: 'suite:atende-paco', sectionId: 'suite-clients' })).toBe('Atende Paco')
    expect(outsideSuite({ sectionAuto: 'repo:SoftwareBeesy/beesy-bee', sectionId: 'sec-abc-123' })).toBe('beesy-bee')
  })

  it('treats a missing folder as outside', () => {
    expect(outsideSuite({ sectionAuto: 'suite:falepaco', sectionId: null })).toBe('FalePaco')
  })
})
