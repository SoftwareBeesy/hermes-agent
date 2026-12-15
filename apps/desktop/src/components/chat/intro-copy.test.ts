import { expect, it } from 'vitest'

import stock from './intro-copy.jsonl?raw'

type IntroCopyLine = {
  headline: string
  body: string
}

it('keeps the retired brand name out of every shipped intro headline and body', () => {
  const lines = stock
    .trim()
    .split('\n')
    .map(line => JSON.parse(line) as IntroCopyLine)

  const offenders = lines.flatMap((line, index) =>
    (['headline', 'body'] as const)
      .filter(field => /hermes/i.test(line[field]))
      .map(field => `line ${index + 1} ${field}: ${line[field]}`)
  )

  expect(offenders).toEqual([])
})
