/**
 * PAINELCONV6b: the "Em andamento" pane is delivered in Portuguese. Every
 * `ongoing.*` key the pane renders is listed here; if the `pt` bundle stops
 * overriding one, the spread of `en` leaks the English string and the scan
 * fails. The list is fixed on purpose — it mirrors the `k.ongoing.*` reads in
 * `ongoing.tsx` and the components it mounts.
 */

import { describe, expect, it } from 'vitest'

import { en, pt } from './i18n'

type Ongoing = (typeof en)['ongoing']
type OngoingKey = keyof Ongoing

const KEYS_USED_BY_PANE: OngoingKey[] = [
  'title',
  'subtitle',
  'pickBot',
  'empty',
  'unavailable',
  'loadFailed',
  'retry',
  'groupRunning',
  'groupWaitingYou',
  'groupWaitingWork',
  'noBlockReason',
  'groupQueue',
  'groupDone',
  'summary',
  'delegatedTo',
  'waiting',
  'needs',
  'stuck',
  'dependency',
  'age',
  'noSubject',
  'noConversation',
  'noConversationHint',
  'subjectCounts',
  'more'
]

const SAMPLE_ARGS: Partial<Record<OngoingKey, unknown[]>> = {
  subtitle: ['bee-dev', '18:00'],
  summary: [2, 3, 4, 5, 1, 6],
  delegatedTo: ['jarvis'],
  waiting: [2],
  age: ['3 h'],
  subjectCounts: [2, 3, 4, 5],
  more: [5]
}

const resolve = (bundle: typeof en, key: OngoingKey): string => {
  const value = bundle.ongoing[key] as unknown

  if (typeof value === 'function') {
    return (value as (...args: unknown[]) => string)(...(SAMPLE_ARGS[key] ?? []))
  }

  return value as string
}

describe('the Em andamento pane speaks Portuguese', () => {
  it('titles the pane in Portuguese, never "In progress"', () => {
    expect(pt.ongoing.title).toBe('Em andamento')
    expect(pt.ongoing.title).not.toBe(en.ongoing.title)
    expect(pt.ongoing.title).not.toBe('In progress')
  })

  it('overrides every key the pane renders, so none falls back to English', () => {
    for (const key of KEYS_USED_BY_PANE) {
      expect(pt.ongoing[key], `missing pt text for ongoing.${key}`).toBeDefined()
      expect(resolve(pt, key), `ongoing.${key} still falls back to en`).not.toBe(resolve(en, key))
    }
  })

  it('words the no-conversation hint in Portuguese', () => {
    expect(pt.ongoing.noConversationHint).toBe('Cards criados antes de o card passar a guardar a conversa.')
  })
})
