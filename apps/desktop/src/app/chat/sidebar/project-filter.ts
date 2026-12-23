/**
 * Narrow the persisted sidebar project filter to ids the ACTIVE tree resolves.
 * The filter's storage is shared across profiles and outlives project
 * deletes/rebuilds, so ids that resolve nowhere must be inert, not fatal
 * (#96246, #97762). Fail-open while the tree is still loading.
 */
export function resolveLiveProjectFilter(
  projectFilter: readonly string[],
  tree: readonly { id: string }[] | null | undefined
): readonly string[] {
  if (!projectFilter.length) {
    return projectFilter
  }

  if (!tree || !tree.length) {
    return []
  }

  const liveIds = new Set(tree.map(project => project.id))

  return projectFilter.filter(id => liveIds.has(id))
}

/**
 * The overview lists every project the active tree resolves, auto-promoted
 * repos included: a checkout discovered on disk is a place to start work even
 * before it owns a session (PAINELBEEREPO1, reversing #53004). The escape
 * hatch is `$dismissedAutoProjectIds`, applied before this seam, so dismissing
 * a repo still hides it. Explicit projects and the Home bucket always render —
 * the user created or kept those.
 *
 * Kept as the overview's single visibility seam even though its old
 * "session-bearing" narrowing is gone, so callers have one place to look.
 */
export function filterToSessionBearingProjects<T extends { isAuto?: boolean; isNoProject?: boolean; sessionCount?: number }>(
  projects: readonly T[]
): T[] {
  return [...projects]
}
