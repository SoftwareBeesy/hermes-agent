import { dismissNotification, notify } from '@/store/notifications'

export const MODEL_SWITCH_PENDING_DELAY_MS = 250

interface PendingSwitch {
  count: number
  timer: number
}

const pending = new Map<string, PendingSwitch>()

export function modelSwitchPendingNotificationId(sessionId: string): string {
  return `model-switch-pending-${sessionId}`
}

export function beginModelSwitchPending(sessionId: string, label: string): () => void {
  const id = modelSwitchPendingNotificationId(sessionId)
  const active = pending.get(id)

  if (active) {
    active.count += 1
  } else {
    const timer = window.setTimeout(() => {
      pending.delete(id)
      notify({ id, kind: 'info', message: label, persistent: true })
    }, MODEL_SWITCH_PENDING_DELAY_MS)

    pending.set(id, { count: 1, timer })
  }

  let finished = false

  return () => {
    if (finished) {
      return
    }

    finished = true
    const current = pending.get(id)

    if (!current) {
      dismissNotification(id)

      return
    }

    current.count -= 1

    if (current.count > 0) {
      return
    }

    pending.delete(id)
    window.clearTimeout(current.timer)
    dismissNotification(id)
  }
}
