/** Arm the short "show the done state, then close" timer a dialog runs after a
 *  successful save. Cleanup on unmount cannot cover a jsdom that is torn down
 *  without unmounting React: the timer then comes due with no `window`, and
 *  calling onClose dispatches an update into React that reads it
 *  (ReferenceError: window is not defined). Guard at the fire point, not only
 *  in the cleanup, and hand the handle back so the caller can clear it. */
export function closeAfter(onClose: () => void, delayMs: number): number {
  return window.setTimeout(() => {
    if (typeof window === 'undefined') {
      return
    }

    onClose()
  }, delayMs)
}
