import { atom } from 'nanostores'

export interface QueuedModelSwitch {
  applying: boolean
  model: string
  provider: string
}

// Shared by every surface that can start (or stop) a pick for the same session: the
// composer's menu and the picker overlay are separate hook instances.
export const $modelSwitchQueue = atom<Record<string, QueuedModelSwitch>>({})

export function readModelSwitchQueued(key: string): QueuedModelSwitch | undefined {
  return $modelSwitchQueue.get()[key]
}

export function markModelSwitchQueued(key: string, model: string, provider: string): void {
  $modelSwitchQueue.set({ ...$modelSwitchQueue.get(), [key]: { applying: false, model, provider } })
}

export function markModelSwitchApplying(key: string, model: string): void {
  const current = $modelSwitchQueue.get()[key]

  if (!current || current.model !== model) {
    return
  }

  $modelSwitchQueue.set({ ...$modelSwitchQueue.get(), [key]: { ...current, applying: true } })
}

export function clearModelSwitchQueued(key: string, model?: string): void {
  const current = $modelSwitchQueue.get()[key]

  if (!current || (model !== undefined && current.model !== model)) {
    return
  }

  const next = { ...$modelSwitchQueue.get() }
  delete next[key]
  $modelSwitchQueue.set(next)
}

export function resetModelSwitchQueue(): void {
  $modelSwitchQueue.set({})
}
