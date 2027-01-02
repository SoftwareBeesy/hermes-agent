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
  type OngoingSubjectCounts,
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

/** Blocked sub-order: what waits on a person first, then what waits on other
 *  work (the server's `while_waiting`, never re-derived from `block_kind`). */
const waitsForOperator = (task: OngoingRow): boolean => task.while_waiting === 'operator'

const rankOf = (task: KanbanTask): number => (STATUS_RANK[task.status] ?? 6) * 10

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
  counts: {
    blocked: number
    delegated: number
    done: number
    no_conversation: number
    queue: number
    running: number
    waiting: number
    waiting_operator: number
    waiting_work: number
  }
  done: OngoingRow[]
  now: number
  /** Cards with no card↔conversation link, rendered in their own "Sem conversa"
   *  block when the read is scoped to a focused session (empty otherwise). */
  noConversation: OngoingRow[]
  queue: OngoingRow[]
  running: OngoingRow[]
  subjects: OngoingSubjectBucket[]
  total: number
}

/** One subject's rows, already grouped by state and in the pane's order. */
export interface OngoingSubjectBucket {
  blocked: OngoingRow[]
  counts: OngoingSubjectCounts
  done: OngoingRow[]
  queue: OngoingRow[]
  running: OngoingRow[]
  subject: null | string
}

const SUBJECT_MAX_CHARS = 40

/** The first `[assunto]` title prefix, stripped to 40 chars; null when absent.
 *  Mirrors the backend so an older payload (rows without `subject`) still
 *  groups instead of collapsing everything into "Sem assunto". */
export function subjectOfTitle(title: string): null | string {
  if (!title.startsWith('[')) {
    return null
  }

  const end = title.indexOf(']', 1)

  if (end < 0) {
    return null
  }

  const subject = title.slice(1, end).trim().slice(0, SUBJECT_MAX_CHARS)

  return subject || null
}

const rowSubject = (row: OngoingRow): null | string =>
  row.subject === undefined ? subjectOfTitle(row.title) : row.subject

const liveTotal = (counts: OngoingSubjectCounts): number => counts.running + counts.blocked + counts.queue

/** Live total desc (done is history), then name asc, and "Sem assunto" last. */
const subjectOrder = (
  a: { counts: OngoingSubjectCounts; subject: null | string },
  b: { counts: OngoingSubjectCounts; subject: null | string }
): number => {
  if (a.subject === b.subject) {
    return 0
  }

  if (a.subject === null) {
    return 1
  }

  if (b.subject === null) {
    return -1
  }

  return liveTotal(b.counts) - liveTotal(a.counts) || a.subject.localeCompare(b.subject)
}

/** One bucket per subject, sharing the already-ordered rows. */
function groupBySubject(
  groups: { blocked: OngoingRow[]; done: OngoingRow[]; queue: OngoingRow[]; running: OngoingRow[] },
  declared: (null | string)[] | null
): OngoingSubjectBucket[] {
  const buckets = new Map<null | string, OngoingSubjectBucket>()

  const push = (row: OngoingRow, state: 'blocked' | 'done' | 'queue' | 'running') => {
    const subject = rowSubject(row)
    let bucket = buckets.get(subject)

    if (!bucket) {
      bucket = {
        blocked: [],
        counts: { blocked: 0, done: 0, queue: 0, running: 0 },
        done: [],
        queue: [],
        running: [],
        subject
      }
      buckets.set(subject, bucket)
    }

    bucket[state].push(row)
    bucket.counts[state] += 1
  }

  for (const row of groups.running) {
    push(row, 'running')
  }

  for (const row of groups.blocked) {
    push(row, 'blocked')
  }

  for (const row of groups.queue) {
    push(row, 'queue')
  }

  for (const row of groups.done) {
    push(row, 'done')
  }

  const ordered: OngoingSubjectBucket[] = []

  if (declared) {
    for (const subject of declared) {
      const bucket = buckets.get(subject)

      if (bucket && !ordered.includes(bucket)) {
        ordered.push(bucket)
      }
    }
  }

  // A row whose subject the server did not list still renders, never dropped.
  const rest = [...buckets.values()].filter(bucket => !ordered.includes(bucket)).sort(subjectOrder)

  return [...ordered, ...rest]
}

const byAge = (a: KanbanTask, b: KanbanTask) => (a.created_at ?? 0) - (b.created_at ?? 0) || a.id.localeCompare(b.id)

/** Blocked order mirrors the server: operator waits first, then work waits,
 *  each oldest block first (`blocked_at`, falling back to `created_at`). */
const byBlocked = (a: OngoingRow, b: OngoingRow) =>
  Number(waitsForOperator(b)) - Number(waitsForOperator(a)) ||
  (a.blocked_at ?? a.created_at ?? 0) - (b.blocked_at ?? b.created_at ?? 0) ||
  a.id.localeCompare(b.id)

/** Newest completion first (mirrors the backend's `completed_at DESC`). */
const byCompletedDesc = (a: OngoingRow, b: OngoingRow) =>
  (b.completed_at ?? 0) - (a.completed_at ?? 0) || b.id.localeCompare(a.id)

/** Build the pane's view model from one bot's `/ongoing` payload. Pure —
 *  unit-tested. Running before review, blocked by kind oldest-first, queue in
 *  the backend's dispatch order (priority DESC, created_at ASC), done newest
 *  completion first. With `focusedSessionId`, only that conversation's rows
 *  enter the subject groups; cards with no link go to `noConversation` (never
 *  another conversation's cards). */
export function buildBotOngoing(
  payload: OngoingPayload | null | undefined,
  focusedSessionId?: null | string
): OngoingModel {
  const conversationId = (focusedSessionId ?? '').trim() || null
  const inConversation = (row: OngoingRow): boolean => !conversationId || row.session_id === conversationId
  const isLegacy = (row: OngoingRow): boolean => Boolean(conversationId) && !row.session_id

  const rawRunning = payload?.groups.running ?? []
  const rawBlocked = payload?.groups.blocked ?? []
  const rawQueue = payload?.groups.queue ?? []
  const rawDone = payload?.groups.done ?? []

  const running = rawRunning.filter(inConversation).sort((a, b) => rankOf(a) - rankOf(b) || byAge(a, b))
  const blocked = rawBlocked.filter(inConversation).sort(byBlocked)
  const queue = rawQueue.filter(inConversation)
  const done = rawDone.filter(inConversation).sort(byCompletedDesc)

  const noConversation = conversationId
    ? [
        ...rawRunning.filter(isLegacy).sort((a, b) => rankOf(a) - rankOf(b) || byAge(a, b)),
        ...rawBlocked.filter(isLegacy).sort(byBlocked),
        ...rawQueue.filter(isLegacy),
        ...rawDone.filter(isLegacy).sort(byCompletedDesc)
      ]
    : []

  const delegated = [...running, ...blocked, ...queue].filter(row => row.origin === 'delegated').length
  const waitingOperator = blocked.filter(waitsForOperator).length
  const waitingWork = blocked.length - waitingOperator

  return {
    blocked,
    boards: payload?.boards ?? [],
    counts: {
      blocked: waitingOperator + waitingWork,
      delegated,
      done: done.length,
      no_conversation: noConversation.length,
      queue: queue.length,
      running: running.length,
      waiting: blocked.filter(needsYou).length,
      waiting_operator: waitingOperator,
      waiting_work: waitingWork
    },
    done,
    noConversation,
    now: payload?.now ?? Math.floor(Date.now() / 1000),
    queue,
    running,
    subjects: groupBySubject(
      { blocked, done, queue, running },
      payload?.subjects ? payload.subjects.map(item => item.subject) : null
    ),
    total: running.length + blocked.length + queue.length + done.length + noConversation.length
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
    const rem = minutes % 60

    return rem ? `${hours} h ${rem}` : `${hours} h`
  }

  const days = Math.floor(hours / 24)
  const remHours = hours % 24

  return remHours ? `${days} d ${remHours} h` : `${days} d`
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
  // A stopped line always says why it is stopped: the written reason, or the
  // honest "not recorded" — never a raw task id (D-065).
  const reason = row.status === 'blocked' ? (row.block_reason ?? k.ongoing.noBlockReason) : null

  const open = () => {
    $pendingOpenTask.set({ board: row.board, id: row.id })
    host.navigate('/kanban')
  }

  return (
    <li>
      <button
        className={cn(
          'flex w-full flex-col rounded px-1 py-0.5 text-left text-[0.6875rem] leading-tight',
          'transition-colors hover:bg-(--chrome-action-hover)'
        )}
        onClick={open}
        type="button"
      >
        <span className="flex w-full items-center gap-1.5">
          <span className="size-1.5 shrink-0 rounded-full" style={{ backgroundColor: TONE_COLOR[tone] }} />
          <span className="min-w-0 flex-1 truncate">{row.title}</span>
          {row.origin === 'delegated' && (
            <span className="shrink-0 rounded-full bg-(--ui-bg-quaternary) px-1 py-px text-[0.5625rem] text-(--ui-text-tertiary)">
              {k.ongoing.delegatedTo(row.owner ?? null)}
            </span>
          )}
          <span className="shrink-0 rounded-full bg-(--ui-bg-quaternary) px-1 py-px text-[0.5625rem] text-(--ui-text-tertiary)">
            {row.board_name || row.board}
          </span>
          {age && (
            <span className="shrink-0 text-[0.5625rem] tabular-nums text-(--ui-text-tertiary)">
              {k.ongoing.age(age)}
            </span>
          )}
          <StatusTag task={row} />
        </span>
        {reason && (
          <span className="mt-0.5 min-w-0 text-[0.625rem] leading-tight text-(--ui-text-tertiary)">{reason}</span>
        )}
      </button>
    </li>
  )
}

const GROUP_COLOR = {
  done: TONE_COLOR.done,
  queue: TONE_COLOR.queue,
  running: TONE_COLOR.running
}

/** Longest subject line the pane keeps one row deep; the rest is "mais N". */
const SUBJECT_ROW_LIMIT = 50

function ListSection({ color, now, rows, title }: { color: string; now: number; rows: OngoingRow[]; title: string }) {
  if (!rows.length) {
    return null
  }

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

interface SectionSpec {
  color: string
  rows: OngoingRow[]
  title: string
}

const clipSubject = (subject: string): string =>
  subject.length > SUBJECT_MAX_CHARS ? `${subject.slice(0, SUBJECT_MAX_CHARS).trimEnd()}…` : subject

/** One subject: a header with its counts, then a subsection per non-empty
 *  state (a person wait vs. a work wait stays split), capped at 50 rows. */
function SubjectBlock({ now, subject }: { now: number; subject: OngoingSubjectBucket }) {
  const k = useKanban()
  const operator = subject.blocked.filter(waitsForOperator)
  const work = subject.blocked.filter(row => !waitsForOperator(row))

  const specs: SectionSpec[] = (
    [
      { color: TONE_COLOR.running, rows: subject.running, title: k.ongoing.groupRunning },
      { color: TONE_COLOR.needs, rows: operator, title: k.ongoing.groupWaitingYou },
      { color: TONE_COLOR.dependency, rows: work, title: k.ongoing.groupWaitingWork },
      { color: GROUP_COLOR.queue, rows: subject.queue, title: k.ongoing.groupQueue },
      { color: GROUP_COLOR.done, rows: subject.done, title: k.ongoing.groupDone }
    ] satisfies SectionSpec[]
  ).filter(spec => spec.rows.length > 0)

  const total = specs.reduce((sum, spec) => sum + spec.rows.length, 0)
  let remaining = SUBJECT_ROW_LIMIT

  const capped = specs
    .map(spec => {
      const rows = spec.rows.slice(0, Math.max(0, remaining))
      remaining -= rows.length

      return { ...spec, rows }
    })
    .filter(spec => spec.rows.length > 0)

  const hidden = total - Math.min(total, SUBJECT_ROW_LIMIT)
  const label = subject.subject === null ? k.ongoing.noSubject : clipSubject(subject.subject)

  return (
    <section className="mb-3" data-subject={subject.subject ?? ''} data-testid="ongoing-subject">
      <div className="mb-1 flex items-baseline gap-1.5 text-[0.6875rem] font-semibold text-foreground">
        <span className="min-w-0 truncate">{label}</span>
        <span className="shrink-0 text-[0.625rem] font-normal tabular-nums text-(--ui-text-tertiary)">
          {k.ongoing.subjectCounts(
            subject.counts.running,
            subject.counts.blocked,
            subject.counts.queue,
            subject.counts.done
          )}
        </span>
      </div>
      {capped.map(spec => (
        <ListSection color={spec.color} key={spec.title} now={now} rows={spec.rows} title={spec.title} />
      ))}
      {hidden > 0 && <p className="text-[0.625rem] text-(--ui-text-tertiary)">{k.ongoing.more(hidden)}</p>}
    </section>
  )
}

/** Cards created before the card↔conversation link, rendered apart from the
 *  focused conversation so they neither hide nor impersonate its work. */
function NoConversationBlock({ now, rows }: { now: number; rows: OngoingRow[] }) {
  const k = useKanban()

  return (
    <section className="mb-3" data-testid="ongoing-no-conversation">
      <div className="mb-1 flex items-baseline gap-1.5 text-[0.6875rem] font-semibold text-foreground">
        <span className="min-w-0 truncate">{k.ongoing.noConversation}</span>
        <span className="shrink-0 text-[0.625rem] font-normal tabular-nums text-(--ui-text-tertiary)">
          {rows.length}
        </span>
      </div>
      <p className="mb-1 text-[0.625rem] leading-tight text-(--ui-text-tertiary)">{k.ongoing.noConversationHint}</p>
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
  const focusedSessionId = useValue(host.state.focusedSessionId)
  const sessionId = (focusedSessionId ?? '').trim() || null

  // One bot's readout over every board; the profile plus the focused conversation
  // are the whole query key, so a focus change is a clean cache miss (never
  // another bot's or another conversation's rows).
  const { data, error, refetch } = useQuery({
    queryFn: () => fetchOngoing(profile, sessionId),
    queryKey: ongoingKey(scope, profile, sessionId),
    enabled: Boolean(profile),
    refetchInterval: 60_000
  })

  const model = useMemo(() => buildBotOngoing(data, sessionId), [data, sessionId])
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
              model.counts.delegated,
              model.counts.no_conversation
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
          {model.subjects.map(subject => (
            <SubjectBlock key={subject.subject ?? '__no_subject__'} now={now} subject={subject} />
          ))}
          {model.noConversation.length > 0 && <NoConversationBlock now={now} rows={model.noConversation} />}
        </div>
      )}
    </div>
  )
}
