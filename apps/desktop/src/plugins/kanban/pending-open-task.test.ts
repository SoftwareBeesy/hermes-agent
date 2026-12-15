/**
 * Cross-board adoption for a row clicked in the ongoing pane: the board page
 * must switch to the row's board BEFORE opening the drawer, and consume the
 * request exactly once so a remount never reopens a card the user closed.
 */

import { beforeEach, describe, expect, it } from 'vitest'

import { $boardSlug, $pendingOpenTask } from './api'
import { takePendingOpenTask } from './board'

beforeEach(() => {
  $boardSlug.set('')
  $pendingOpenTask.set(null)
})

describe('takePendingOpenTask', () => {
  it('consumes the pending request exactly once', () => {
    $boardSlug.set('alpha')
    $pendingOpenTask.set({ board: 'alpha', id: 't_1' })

    expect(takePendingOpenTask()).toEqual({ board: 'alpha', id: 't_1' })
    expect($pendingOpenTask.get()).toBeNull()

    // A later mount/effect sees nothing to reopen.
    expect(takePendingOpenTask()).toBeNull()
  })

  it('adopts a different board before returning the task', () => {
    $boardSlug.set('alpha')
    $pendingOpenTask.set({ board: 'beta', id: 't_2' })

    expect(takePendingOpenTask()).toEqual({ board: 'beta', id: 't_2' })
    expect($boardSlug.get()).toBe('beta')
  })

  it('keeps the focused board when the task lives on it', () => {
    $boardSlug.set('alpha')
    $pendingOpenTask.set({ board: 'alpha', id: 't_3' })

    takePendingOpenTask()

    expect($boardSlug.get()).toBe('alpha')
  })

  it('navigates nowhere when nothing is pending', () => {
    $boardSlug.set('alpha')

    expect(takePendingOpenTask()).toBeNull()
    expect($boardSlug.get()).toBe('alpha')
  })
})
