// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { dismissNotification, notify } from '@/store/notifications'

import { beginModelSwitchPending, MODEL_SWITCH_PENDING_DELAY_MS } from './model-switch-pending'

vi.mock('@/store/notifications', () => ({
  dismissNotification: vi.fn(),
  notify: vi.fn()
}))

describe('beginModelSwitchPending', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.mocked(notify).mockClear()
    vi.mocked(dismissNotification).mockClear()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('does not notify before the delay and shows the label after it', () => {
    beginModelSwitchPending('s', 'Switching to picked\u2026')

    vi.advanceTimersByTime(MODEL_SWITCH_PENDING_DELAY_MS - 1)
    expect(notify).not.toHaveBeenCalled()

    vi.advanceTimersByTime(1)
    expect(notify).toHaveBeenCalledWith({
      id: 'model-switch-pending-s',
      kind: 'info',
      message: 'Switching to picked\u2026',
      persistent: true
    })
  })

  it('cancels the timer and dismisses the toast when the switch settles', () => {
    const end = beginModelSwitchPending('s', 'Switching to picked\u2026')

    vi.advanceTimersByTime(MODEL_SWITCH_PENDING_DELAY_MS)
    end()

    expect(dismissNotification).toHaveBeenCalledWith('model-switch-pending-s')

    vi.mocked(notify).mockClear()
    const cancelled = beginModelSwitchPending('s', 'Switching to other\u2026')
    cancelled()
    vi.advanceTimersByTime(MODEL_SWITCH_PENDING_DELAY_MS)

    expect(notify).not.toHaveBeenCalled()
  })
})
