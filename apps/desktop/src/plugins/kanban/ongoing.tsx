/**
 * "Em andamento" — the ongoing-work pane that rides the same tab strip as the
 * Scheduled jobs pane (`hermes-bots:routines`). It reads the board snapshot
 * through the SAME query key/poll/socket as the board page (one cache), then
 * groups every parent card's children into a FRONT: a compact header (title +
 * done/total + progress) over the ordered child rows. Read-only — this pane
 * never writes kanban state.
 *
 * Ordering is the work's urgency, not the column layout: running/review first,
 * then blocked (needs_input/capability before dependency), then the queue
 * (ready/todo/scheduled/triage), and done last. A front with a child waiting on
 * a human floats to the top and drives the amber "N frentes esperando você"
 * banner; fronts whose children are all done collapse to a one-line summary at
 * the bottom. Cards that belong to no front land in the "Avulsos" bucket.
 *
 * On a backend that predates the board `links` map, every card is treated as
 * loose, so the pane still lists the work instead of rendering empty.
 */

import { cn, Codicon, host, useQuery, useValue } from '@hermes/plugin-sdk'

import { $boardSlug, boardKey, fetchBoard, useKanbanScope } from './api'
import type { KanbanBoard, KanbanTask } from './types'
import { useKanban } from './ui'

export type OngoingTone = 'dependency' | 'done' | 'needs' | 'queue' | 'running' | 'stuck'

const TONE_COLOR: Record<OngoingTone, string> = {
  needs: '#FFA426',
  stuck: 'var(--destructive, #E04F5F)',
  dependency: '#5b6470',
  running: '#3ABAF4',
  queue: '#8B949E',
  done: '#47C363'
}

/** Dispatch order inside a front. Lower = earlier. */
const STATUS_RANK: Record<string, number> = {
  running: 0,
  review: 1,
  blocked: 2,
  ready: 3,
  scheduled: 4,
  todo: 5,
  triage: 6,
  done: 7,
  archived: 8
}

/** Blocked sub-order: a human decision first, a generic stall next, a
 *  dependency (waiting on other work, not on you) last. */
const blockedRank = (task: KanbanTask): number =>
  task.block_kind === 'needs_input' || task.block_kind === 'capability'
    ? 0
    : task.block_kind === 'dependency'
      ? 2
      : 1

const rankOf = (task: KanbanTask): number =>
  (STATUS_RANK[task.status] ?? 6) * 10 + (task.status === 'blocked' ? blockedRank(task) : 0)

/** Blocked on a person (input, capability, an untyped stall) rather than on
 *  another card's completion. Dependency waits are not "esperando você". */
export const needsYou = (task: KanbanTask): boolean =>
  task.status === 'blocked' && task.block_kind !== 'dependency'

export function ongoingTone(task: KanbanTask): OngoingTone {
  if (task.status === 'done') {
    return 'done'
  }

  if (task.status === 'running' || task.status === 'review') {
    return 'running'
  }

  if (task.status === 'blocked') {
    if (task.block_kind === 'dependency') {
      return 'dependency'
    }

    return task.block_kind === 'needs_input' ? 'needs' : 'stuck'
  }

  return 'queue'
}

export interface OngoingFront {
  parent: KanbanTask
  children: KanbanTask[]
  done: number
  total: number
  /** Children blocked on a person that this profile owns (or that nobody owns). */
  waiting: number
  complete: boolean
}

export interface OngoingModel {
  /** Alert-first, then in-progress, complete fronts last. */
  fronts: OngoingFront[]
  /** Cards with no parent and no children of their own. */
  loose: KanbanTask[]
  /** Distinct fronts with at least one child waiting on this profile. */
  waitingFronts: number
}

/** Build the pane's view model from a board snapshot. Pure — unit-tested. */
export function buildOngoing(board: KanbanBoard | null | undefined, profile: string): OngoingModel {
  const tasks = (board?.columns ?? []).flatMap(column => column.tasks)
  const byId = new Map(tasks.map(task => [task.id, task]))
  const byRank = (a: KanbanTask, b: KanbanTask) => rankOf(a) - rankOf(b) || a.id.localeCompare(b.id)

  const childrenByParent = new Map<string, KanbanTask[]>()

  for (const [parentId, childIds] of Object.entries(board?.links ?? {})) {
    if (!byId.has(parentId)) {
      continue
    }

    const children = childIds
      .map(id => byId.get(id))
      .filter((task): task is KanbanTask => Boolean(task))
      .sort(byRank)

    if (children.length) {
      childrenByParent.set(parentId, children)
    }
  }

  const claimed = new Set<string>()
  const fronts: OngoingFront[] = []

  for (const [parentId, children] of childrenByParent) {
    children.forEach(child => claimed.add(child.id))

    const done = children.filter(child => child.status === 'done').length

    const waiting = children.filter(
      child => needsYou(child) && (!profile || !child.assignee || child.assignee === profile)
    ).length

    fronts.push({
      parent: byId.get(parentId)!,
      children,
      done,
      total: children.length,
      waiting,
      complete: done === children.length
    })
  }

  fronts.sort(
    (a, b) =>
      Number(b.waiting > 0) - Number(a.waiting > 0) ||
      Number(a.complete) - Number(b.complete) ||
      a.parent.title.localeCompare(b.parent.title)
  )

  const loose = tasks
    .filter(task => !claimed.has(task.id) && !childrenByParent.has(task.id))
    .sort(byRank)

  return { fronts, loose, waitingFronts: fronts.filter(front => front.waiting > 0).length }
}

/** Compact "7 h 14" / "14 min" / "2 d 3 h" — never a calendar word like
 *  "ontem". The i18n bundle prefixes it ("há …"). */
export function blockedAgeLabel(blockedAtSec: number | null | undefined, nowSec: number): string {
  if (!blockedAtSec) {
    return ''
  }

  const minutes = Math.max(0, Math.floor((nowSec - blockedAtSec) / 60))

  if (minutes < 60) {
    return `${minutes} min`
  }

  const hours = Math.floor(minutes / 60)

  if (hours < 24) {
    return `${hours} h ${minutes % 60}`
  }

  return `${Math.floor(hours / 24)} d ${hours % 24} h`
}

function Progress({ done, total }: { done: number; total: number }) {
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0

  return (
    <div className="mt-1 h-[3px] w-full overflow-hidden rounded-full" style={{ backgroundColor: '#2b3036' }}>
      <div className="h-full rounded-full" style={{ backgroundColor: TONE_COLOR.done, width: `${pct}%` }} />
    </div>
  )
}

function StatusTag({ task }: { task: KanbanTask }) {
  const k = useKanban()

  if (task.status !== 'blocked') {
    return null
  }

  const tone = ongoingTone(task)

  const label =
    tone === 'needs' ? k.ongoing.needs : tone === 'dependency' ? k.ongoing.dependency : k.ongoing.stuck

  return (
    <span className="shrink-0 text-[0.5625rem] font-medium uppercase tracking-wide" style={{ color: TONE_COLOR[tone] }}>
      {label}
    </span>
  )
}

function TaskRow({ now, profile, task }: { now: number; profile: string; task: KanbanTask }) {
  const k = useKanban()
  const tone = ongoingTone(task)
  const color = TONE_COLOR[tone]
  const done = task.status === 'done'
  const age = task.status === 'blocked' ? blockedAgeLabel(task.blocked_at, now) : ''

  return (
    <li className={cn('flex items-center gap-1.5 text-[0.6875rem] leading-tight', done && 'opacity-55')}>
      <span className="size-1.5 shrink-0 rounded-full" style={{ backgroundColor: color }} />
      <span
        className={cn(
          'min-w-0 flex-1 truncate',
          tone === 'queue' && 'text-(--ui-text-tertiary)',
          done && 'text-(--ui-text-tertiary) line-through'
        )}
      >
        {task.title || task.id}
      </span>
      {profile && task.assignee === profile && !done && (
        <span className="shrink-0 rounded-full bg-(--ui-bg-quaternary) px-1 py-px text-[0.5625rem] text-(--ui-text-tertiary)">
          {k.ongoing.withYou}
        </span>
      )}
      {age && <span className="shrink-0 text-[0.5625rem] tabular-nums text-(--ui-text-tertiary)">{k.ongoing.age(age)}</span>}
      <StatusTag task={task} />
    </li>
  )
}

function FrontCard({ front, now, profile }: { front: OngoingFront; now: number; profile: string }) {
  const k = useKanban()

  return (
    <section className="mb-2 rounded-md border border-(--ui-stroke-tertiary) bg-(--ui-bg-elevated) p-2">
      <div className="flex items-center gap-1.5">
        <Codicon name={front.complete ? 'pass' : 'project'} size="0.8rem" />
        <span
          className={cn(
            'min-w-0 flex-1 truncate text-[0.75rem] font-medium',
            front.complete && 'text-(--ui-text-tertiary)'
          )}
          style={front.waiting > 0 ? { color: TONE_COLOR.needs } : undefined}
        >
          {front.parent.title || front.parent.id}
        </span>
        <span className="shrink-0 text-[0.625rem] tabular-nums text-(--ui-text-tertiary)">
          {front.done}/{front.total}
        </span>
        {front.waiting > 0 && <span className="size-1.5 rounded-full" style={{ backgroundColor: TONE_COLOR.needs }} />}
      </div>
      {!front.complete && (
        <>
          <Progress done={front.done} total={front.total} />
          <ul className="mt-1.5 flex flex-col gap-1">
            {front.children.map(child => (
              <TaskRow key={child.id} now={now} profile={profile} task={child} />
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

function clock(sec: number): string {
  return new Date(sec * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

/** The live tab label — rendered under the app's i18n provider. */
export function OngoingTabTitle() {
  const k = useKanban()

  return <>{k.ongoing.title}</>
}

export function OngoingPane() {
  const k = useKanban()
  const scope = useKanbanScope()
  const slug = useValue($boardSlug)
  const profile = useValue(host.state.profile)

  // Same key/poll as the board page: one cache entry, invalidated by the
  // kanban socket. No second timer.
  const { data: board } = useQuery({
    queryFn: () => fetchBoard(false),
    queryKey: boardKey(scope, slug, false),
    refetchInterval: 60_000
  })

  const now = board?.now ?? Math.floor(Date.now() / 1000)
  const model = buildOngoing(board, profile)
  const active = model.fronts.filter(front => !front.complete)
  const complete = model.fronts.filter(front => front.complete)
  const empty = !board || (active.length === 0 && complete.length === 0 && model.loose.length === 0)

  return (
    <div className="flex h-full flex-col overflow-auto px-3 py-3 text-foreground">
      <header className="mb-2 shrink-0">
        <div
          className="text-[0.75rem] font-semibold uppercase tracking-[0.08em]"
          style={{ color: '#8b949e' }}
        >
          {k.ongoing.title}
        </div>
        <div className="mt-0.5 text-[0.625rem] text-(--ui-text-tertiary)">
          {k.ongoing.measured(slug || k.ongoing.currentBoard, clock(now))}
        </div>
      </header>

      {model.waitingFronts > 0 && (
        <div
          className="mb-2 flex shrink-0 items-center gap-1.5 rounded-md border px-2 py-1.5 text-[0.6875rem] font-medium"
          style={{ backgroundColor: '#3a2a12', borderColor: '#FFA426', color: '#FFA426' }}
        >
          <Codicon name="warning" size="0.8rem" />
          <span>{k.ongoing.waiting(model.waitingFronts)}</span>
        </div>
      )}

      {empty ? (
        <p className="text-[0.6875rem] text-(--ui-text-tertiary)">{k.ongoing.empty}</p>
      ) : (
        <div className="min-h-0 flex-1">
          {active.map(front => (
            <FrontCard front={front} key={front.parent.id} now={now} profile={profile} />
          ))}

          {model.loose.length > 0 && (
            <section className="mb-2">
              <div className="mb-1 flex items-center gap-1.5 text-[0.625rem] font-medium uppercase tracking-wide text-(--ui-text-tertiary)">
                {k.ongoing.loose}
                <span className="tabular-nums">{model.loose.length}</span>
              </div>
              <ul className="flex flex-col gap-1 rounded-md border border-(--ui-stroke-tertiary) bg-(--ui-bg-elevated) p-2">
                {model.loose.map(task => (
                  <TaskRow key={task.id} now={now} profile={profile} task={task} />
                ))}
              </ul>
            </section>
          )}

          {complete.length > 0 && (
            <section className="mb-2 opacity-80">
              <div className="mb-1 flex items-center gap-1.5 text-[0.625rem] font-medium uppercase tracking-wide text-(--ui-text-tertiary)">
                {k.ongoing.done}
                <span className="tabular-nums">{complete.length}</span>
              </div>
              {complete.map(front => (
                <FrontCard front={front} key={front.parent.id} now={now} profile={profile} />
              ))}
            </section>
          )}
        </div>
      )}
    </div>
  )
}
