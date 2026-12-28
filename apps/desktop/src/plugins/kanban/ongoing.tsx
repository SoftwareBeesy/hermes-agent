/**
 * "Em andamento" — the ongoing-work pane that rides the same tab strip as the
 * Scheduled jobs pane (`hermes-bots:routines`). It follows the FOCUSED bot
 * (the chat the user is looking at) and asks the backend for that profile's
 * live activities across EVERY board, so work started from another board still
 * shows up here. Read-only — this pane never writes kanban state.
 *
 * Ordering is the work's urgency, not the column layout: running/review first,
 * then blocked (needs_input/capability before a generic stall before
 * dependency), then the queue (ready/todo/triage/scheduled). `done`/`archived`
 * never enter the pane. Clicking a row parks `{board, id}` in
 * `$pendingOpenTask` and navigates; the board page adopts the board and opens
 * the drawer, so a cross-board row lands on its own board.
 */

import { cn, host, useQuery, useValue } from '@hermes/plugin-sdk'
import { useMemo } from 'react'

import {
  $pendingOpenTask,
  fetchOngoing,
  type OngoingBoard,
  ongoingKey,
  type OngoingPayload,
  type OngoingRow,
  useKanbanScope
} from './api'
import type { KanbanTask } from './types'
import { useKanban } from './ui'

export type OngoingTone = 'dependency' | 'done' | 'needs' | 'queue' | 'running' | 'stuck'

/** An older bee.bot backend does not serve `GET /ongoing` (JSON-RPC `-32601`
 *  or a plain 404). Mirrors `hermes-bots/rpc-errors.ts` — plugins share no
 *  code — plus the REST 404 rung this route answers with. Never let the
 *  resulting failure fall through to "nothing in progress": the bot may well
 *  be busy, we simply cannot see it. */
function ongoingEndpointMissing(error: unknown): boolean {
  const code = error && typeof error === 'object' ? (error as { code?: unknown }).code : undefined

  if (typeof code === 'number') {
    return code === -32601 || code === 404
  }

  const status = error && typeof error === 'object' ? (error as { status?: unknown }).status : undefined

  if (typeof status === 'number' && status === 404) {
    return true
  }

  return /method not found|-32601|unknown method|no such method|not found/i.test(
    error instanceof Error ? error.message : String(error)
  )
}

const TONE_COLOR: Record<OngoingTone, string> = {
  needs: '#FFA426',
  stuck: 'var(--destructive, #E04F5F)',
  dependency: '#5b6470',
  running: '#3ABAF4',
  queue: '#8B949E',
  done: '#47C363'
}

/** Dispatch order inside a group. Lower = earlier. */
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
  task.block_kind === 'needs_input' || task.block_kind === 'capability' ? 0 : task.block_kind === 'dependency' ? 2 : 1

const rankOf = (task: KanbanTask): number =>
  (STATUS_RANK[task.status] ?? 6) * 10 + (task.status === 'blocked' ? blockedRank(task) : 0)

/** Blocked on a person (input, capability, an untyped stall) rather than on
 *  another card's completion. Dependency waits are not "esperando você". */
export const needsYou = (task: KanbanTask): boolean => task.status === 'blocked' && task.block_kind !== 'dependency'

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

export interface OngoingModel {
  blocked: OngoingRow[]
  boards: OngoingBoard[]
  counts: { blocked: number; delegated: number; done: number; queue: number; running: number; waiting: number }
  done: OngoingRow[]
  now: number
  queue: OngoingRow[]
  running: OngoingRow[]
  total: number
}

const byAge = (a: KanbanTask, b: KanbanTask) => (a.created_at ?? 0) - (b.created_at ?? 0) || a.id.localeCompare(b.id)

/** Newest completion first (mirrors the backend's `completed_at DESC`). */
const byCompletedDesc = (a: OngoingRow, b: OngoingRow) =>
  (b.completed_at ?? 0) - (a.completed_at ?? 0) || b.id.localeCompare(a.id)

/** Build the pane's view model from one bot's `/ongoing` payload. Pure —
 *  unit-tested. Running before review, blocked by kind oldest-first, queue in
 *  the backend's dispatch order (priority DESC, created_at ASC), done newest
 *  completion first. */
export function buildBotOngoing(payload: OngoingPayload | null | undefined): OngoingModel {
  const running = [...(payload?.groups.running ?? [])].sort((a, b) => rankOf(a) - rankOf(b) || byAge(a, b))
  const blocked = [...(payload?.groups.blocked ?? [])].sort((a, b) => blockedRank(a) - blockedRank(b) || byAge(a, b))
  const queue = [...(payload?.groups.queue ?? [])]
  const done = [...(payload?.groups.done ?? [])].sort(byCompletedDesc)
  const delegated = [...running, ...blocked, ...queue].filter(row => row.origin === 'delegated').length

  return {
    blocked,
    boards: payload?.boards ?? [],
    counts: {
      blocked: blocked.length,
      delegated,
      done: done.length,
      queue: queue.length,
      running: running.length,
      waiting: blocked.filter(needsYou).length
    },
    done,
    now: payload?.now ?? Math.floor(Date.now() / 1000),
    queue,
    running,
    total: running.length + blocked.length + queue.length + done.length
  }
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

function StatusTag({ task }: { task: KanbanTask }) {
  const k = useKanban()

  if (task.status !== 'blocked') {
    return null
  }

  const tone = ongoingTone(task)

  const label = tone === 'needs' ? k.ongoing.needs : tone === 'dependency' ? k.ongoing.dependency : k.ongoing.stuck

  return (
    <span className="shrink-0 text-[0.5625rem] font-medium uppercase tracking-wide" style={{ color: TONE_COLOR[tone] }}>
      {label}
    </span>
  )
}

function BotRow({ now, row }: { now: number; row: OngoingRow }) {
  const k = useKanban()
  const tone = ongoingTone(row)
  // Every line carries an age: a blocked card counts from when it blocked,
  // every other live card from when it was created.
  const age = blockedAgeLabel(row.status === 'blocked' ? row.blocked_at : row.created_at, now)

  const open = () => {
    $pendingOpenTask.set({ board: row.board, id: row.id })
    host.navigate('/kanban')
  }

  return (
    <li>
      <button
        className={cn(
          'flex w-full items-center gap-1.5 rounded px-1 py-0.5 text-left text-[0.6875rem] leading-tight',
          'transition-colors hover:bg-(--chrome-action-hover)'
        )}
        onClick={open}
        type="button"
      >
        <span className="size-1.5 shrink-0 rounded-full" style={{ backgroundColor: TONE_COLOR[tone] }} />
        <span className="min-w-0 flex-1 truncate">{row.title || row.id}</span>
        {row.origin === 'delegated' && (
          <span className="shrink-0 rounded-full bg-(--ui-bg-quaternary) px-1 py-px text-[0.5625rem] text-(--ui-text-tertiary)">
            {k.ongoing.delegatedTo(row.owner ?? null)}
          </span>
        )}
        <span className="shrink-0 rounded-full bg-(--ui-bg-quaternary) px-1 py-px text-[0.5625rem] text-(--ui-text-tertiary)">
          {row.board_name || row.board}
        </span>
        {age && (
          <span className="shrink-0 text-[0.5625rem] tabular-nums text-(--ui-text-tertiary)">{k.ongoing.age(age)}</span>
        )}
        <StatusTag task={row} />
      </button>
    </li>
  )
}

type OngoingGroup = 'blocked' | 'done' | 'queue' | 'running'

const GROUP_TITLE = {
  blocked: (k: ReturnType<typeof useKanban>) => k.ongoing.groupBlocked,
  done: (k: ReturnType<typeof useKanban>) => k.ongoing.groupDone,
  queue: (k: ReturnType<typeof useKanban>) => k.ongoing.groupQueue,
  running: (k: ReturnType<typeof useKanban>) => k.ongoing.groupRunning
}

const GROUP_COLOR = {
  blocked: TONE_COLOR.needs,
  done: TONE_COLOR.done,
  queue: TONE_COLOR.queue,
  running: TONE_COLOR.running
}

function GroupSection({ group, now, rows }: { group: OngoingGroup; now: number; rows: OngoingRow[] }) {
  const k = useKanban()

  if (!rows.length) {
    return null
  }

  const title = GROUP_TITLE[group](k)
  const color = GROUP_COLOR[group]

  return (
    <section className="mb-2">
      <div className="mb-1 flex items-center gap-1.5 text-[0.625rem] font-medium uppercase tracking-wide text-(--ui-text-tertiary)">
        <span className="size-1.5 rounded-full" style={{ backgroundColor: color }} />
        {title}
        <span className="tabular-nums">{rows.length}</span>
      </div>
      <ul className="flex flex-col gap-1 rounded-md border border-(--ui-stroke-tertiary) bg-(--ui-bg-elevated) p-2">
        {rows.map(row => (
          <BotRow key={`${row.board}:${row.id}`} now={now} row={row} />
        ))}
      </ul>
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
  const profile = useValue(host.state.focusedSessionProfile)

  // One bot's readout over every board; the profile is the whole query key, so a
  // focus change is a clean cache miss (never another bot's rows).
  const { data, error, refetch } = useQuery({
    queryFn: () => fetchOngoing(profile),
    queryKey: ongoingKey(scope, profile),
    enabled: Boolean(profile),
    refetchInterval: 60_000
  })

  const model = useMemo(() => buildBotOngoing(data), [data])
  const now = model.now
  const empty = !data || model.total === 0
  // Only a first read (no data yet) turns into the error state; a failed
  // background refresh keeps the last honest readout on screen.
  const failure = !data && error ? error : null
  const missing = failure ? ongoingEndpointMissing(failure) : false

  return (
    <div className="flex h-full flex-col overflow-auto px-3 py-3 text-foreground">
      <header className="mb-2 shrink-0">
        <div className="text-[0.75rem] font-semibold uppercase tracking-[0.08em]" style={{ color: '#8b949e' }}>
          {k.ongoing.title}
        </div>
        <div className="mt-0.5 text-[0.625rem] text-(--ui-text-tertiary)">
          {profile ? k.ongoing.subtitle(profile, clock(now)) : k.ongoing.pickBot}
        </div>
        {profile && model.total > 0 && (
          <div className="mt-0.5 text-[0.625rem] tabular-nums text-(--ui-text-tertiary)" data-testid="ongoing-summary">
            {k.ongoing.summary(
              model.counts.running,
              model.counts.blocked,
              model.counts.queue,
              model.counts.done,
              model.counts.delegated
            )}
          </div>
        )}
      </header>

      {!profile ? (
        <p className="text-[0.6875rem] text-(--ui-text-tertiary)">{k.ongoing.pickBot}</p>
      ) : failure ? (
        <div
          className="mb-2 flex shrink-0 flex-col items-start gap-1.5 rounded-md border px-2 py-1.5 text-[0.6875rem]"
          data-testid="ongoing-error"
          role="alert"
          style={{ borderColor: 'var(--destructive, #E04F5F)' }}
        >
          <span>{missing ? k.ongoing.unavailable : k.ongoing.loadFailed}</span>
          <button
            className="rounded border border-(--ui-stroke-tertiary) px-1.5 py-0.5 text-[0.625rem] font-medium transition-colors hover:bg-(--chrome-action-hover)"
            onClick={() => void refetch()}
            type="button"
          >
            {k.ongoing.retry}
          </button>
        </div>
      ) : model.counts.waiting > 0 ? (
        <div
          className="mb-2 flex shrink-0 items-center gap-1.5 rounded-md border px-2 py-1.5 text-[0.6875rem] font-medium"
          data-testid="ongoing-waiting-banner"
          style={{ backgroundColor: '#3a2a12', borderColor: '#FFA426', color: '#FFA426' }}
        >
          <span>{k.ongoing.waiting(model.counts.waiting)}</span>
        </div>
      ) : null}

      {!profile || failure ? null : empty ? (
        <p className="text-[0.6875rem] text-(--ui-text-tertiary)">{k.ongoing.empty}</p>
      ) : (
        <div className="min-h-0 flex-1">
          <GroupSection group="running" now={now} rows={model.running} />
          <GroupSection group="blocked" now={now} rows={model.blocked} />
          <GroupSection group="queue" now={now} rows={model.queue} />
          <GroupSection group="done" now={now} rows={model.done} />
        </div>
      )}
    </div>
  )
}
