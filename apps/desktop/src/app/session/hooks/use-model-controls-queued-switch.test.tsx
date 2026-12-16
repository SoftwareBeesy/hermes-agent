import { act, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { notify, notifyError } from '@/store/notifications'

import {
  A,
  B,
  cleanupRevisionFenceState,
  mountLiveEnvironment,
  resetRevisionFenceState
} from './model-controls-revision-fence-harness'

vi.mock('@/store/notifications', () => ({
  dismissNotification: vi.fn(),
  notify: vi.fn(),
  notifyError: vi.fn()
}))
vi.mock('@/store/confirm', () => ({ confirm: vi.fn() }))

beforeEach(() => {
  resetRevisionFenceState()
  vi.mocked(notify).mockReset()
  vi.mocked(notifyError).mockReset()
})
afterEach(cleanupRevisionFenceState)

async function queuePick(h: ReturnType<typeof mountLiveEnvironment>) {
  let pick!: Promise<boolean | void>

  act(() => {
    pick = h.result.current.controls.selectModel({ model: B.model, provider: B.provider, sessionId: h.sid })
  })

  await act(async () => {
    h.pendingModelReplies[0].reply.resolve({ session_id: h.sid, status: 'deferred' })
    await expect(pick).resolves.toBe(true)
  })

  await waitFor(() => expect(h.result.current.controls.queuedModel).toBe(B.model))
}

describe('queued model switch', () => {
  it('clears the chip when the boundary applies the pick via session.info', async () => {
    const h = mountLiveEnvironment(5)
    await queuePick(h)

    expect(h.result.current.controls.queuedModelApplying).toBe(false)

    h.emitEvent({
      payload: { model: B.model, provider: B.provider, revision: 6, running: false },
      session_id: h.sid,
      type: 'session.info'
    })

    await waitFor(() => expect(h.result.current.controls.queuedModel).toBe(null))
  })

  it('clears the chip when another viewer commits the pick via session.updated', async () => {
    const h = mountLiveEnvironment(5)
    await queuePick(h)

    h.emitEvent({
      payload: { model: B.model, operation: 'model', provider: B.provider, revision: 6 },
      session_id: h.sid,
      type: 'session.updated' as never
    })

    await waitFor(() => expect(h.result.current.controls.queuedModel).toBe(null))
  })

  it('interrupts once and re-sends the queued pick, then clears it when applied', async () => {
    const h = mountLiveEnvironment(5)
    await queuePick(h)

    let stopping!: Promise<void>

    act(() => {
      stopping = h.result.current.controls.stopAndSwitch()
    })

    await waitFor(() => expect(h.interrupts).toEqual([{ session_id: h.sid }]))
    expect(h.result.current.controls.queuedModelApplying).toBe(true)
    await waitFor(() => expect(h.pendingModelReplies).toHaveLength(2))

    h.owner.model = B.model
    h.owner.provider = B.provider
    h.owner.revision = 6
    h.owner.generation = 3

    await act(async () => {
      h.pendingModelReplies[1].reply.resolve({
        execution_generation: 3,
        model: B.model,
        provider: B.provider,
        revision: 6,
        session_id: h.sid
      })
      await stopping
    })

    expect(h.interrupts).toHaveLength(1)
    await waitFor(() => expect(h.result.current.controls.queuedModel).toBe(null))
    expect(h.result.current.controls.queuedModelApplying).toBe(false)
  })

  it('clears the chip and names both models when the boundary refuses the pick', async () => {
    const h = mountLiveEnvironment(5)
    await queuePick(h)

    h.emitEvent({
      payload: {
        model: A.model,
        operation: 'model',
        provider: A.provider,
        reason: 'endpoint_unreachable',
        revision: 5,
        status: 'refused',
        target_model: B.model
      },
      session_id: h.sid,
      type: 'session.updated' as never
    })

    await waitFor(() => expect(h.result.current.controls.queuedModel).toBe(null))
    expect(notify).toHaveBeenCalledWith(
      expect.objectContaining({
        kind: 'error',
        message: "Couldn't switch to model-b — still using model-a."
      })
    )
    expect(notifyError).not.toHaveBeenCalled()
  })
})
