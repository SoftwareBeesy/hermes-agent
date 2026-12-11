import { useCallback, useEffect, useRef, useState } from "react";

/** One kanban card, limited to the fields attention needs. */
export interface AttentionTask {
  status?: string | null;
  assignee?: string | null;
  warnings?: AttentionWarnings | null;
}

export interface AttentionWarnings {
  count?: number;
  kinds?: Record<string, number> | string[];
  latest_at?: number;
  highest_severity?: string | null;
}

/** A board with its tasks normalised into `status -> tasks`. */
export interface AttentionBoard {
  slug: string;
  columns: Record<string, AttentionTask[]>;
}

export interface AttentionCount {
  waiting: number;
  failed: number;
}

export interface AttentionSummary {
  byAssignee: Record<string, AttentionCount>;
  totals: AttentionCount;
}

export const EMPTY_ATTENTION: AttentionSummary = {
  byAssignee: {},
  totals: { waiting: 0, failed: 0 },
};

const WAITING_STATUSES = new Set(["blocked", "triage"]);
const TERMINAL_STATUSES = new Set(["done", "archived"]);
const FAILURE_KINDS = new Set([
  "repeated_failures",
  "repeated_crashes",
  "stale_running",
]);

/** Least → most urgent; mirrors hermes_cli/kanban_diagnostics.py. */
const SEVERITY_ORDER = ["warning", "error", "critical"] as const;
type Severity = (typeof SEVERITY_ORDER)[number];

function severityRank(severity: string | null | undefined): number {
  return SEVERITY_ORDER.indexOf(severity as Severity);
}

/**
 * True when `severity` meets or exceeds `threshold`. Unknown, absent or `null`
 * severities rank below everything, so they never count as failures. The
 * threshold is compared with the same order the backend uses.
 */
export function severityAtOrAbove(
  severity: string | null | undefined,
  threshold: string,
): boolean {
  const rank = severityRank(severity);
  const floor = severityRank(threshold);
  if (rank < 0 || floor < 0) return false;
  return rank >= floor;
}

const POLL_MS = 30_000;

function warningKinds(warnings: AttentionWarnings | null | undefined): string[] {
  const kinds = warnings?.kinds;
  if (!kinds) return [];
  return Array.isArray(kinds) ? kinds : Object.keys(kinds);
}

function isFailed(task: AttentionTask): boolean {
  const status = (task.status ?? "").toLowerCase();
  if (TERMINAL_STATUSES.has(status)) return false;
  const warnings = task.warnings;
  if (!warnings) return false;
  if (severityAtOrAbove(warnings.highest_severity, "error")) return true;
  return warningKinds(warnings).some((kind) => FAILURE_KINDS.has(kind));
}

/**
 * Pure aggregation: classify every card, bucket the counts per assignee and
 * keep a global total. Failure dominates waiting for the row colour, but a
 * card that is both increments both counters.
 */
export function aggregateAttention(
  boards: AttentionBoard[],
): AttentionSummary {
  const byAssignee: Record<string, AttentionCount> = {};
  const totals: AttentionCount = { waiting: 0, failed: 0 };

  for (const board of boards) {
    for (const tasks of Object.values(board.columns)) {
      for (const task of tasks) {
        const status = (task.status ?? "").toLowerCase();
        const waiting = WAITING_STATUSES.has(status);
        const failed = isFailed(task);
        if (!waiting && !failed) continue;

        totals.waiting += waiting ? 1 : 0;
        totals.failed += failed ? 1 : 0;

        const assignee = task.assignee?.trim();
        if (!assignee) continue;
        const entry = (byAssignee[assignee] ??= { waiting: 0, failed: 0 });
        entry.waiting += waiting ? 1 : 0;
        entry.failed += failed ? 1 : 0;
      }
    }
  }

  return { byAssignee, totals };
}

interface KanbanBoardListResponse {
  boards?: { slug?: string }[];
}

interface KanbanBoardResponse {
  // The backend currently returns `columns` as `[{name, tasks}]`; accept the
  // documented `{status: tasks}` map too so a shape change cannot blank the UI.
  columns?:
    | { name?: string; tasks?: AttentionTask[] }[]
    | Record<string, AttentionTask[]>;
}

function normalizeBoard(
  slug: string,
  detail: KanbanBoardResponse,
): AttentionBoard {
  const columns: Record<string, AttentionTask[]> = {};
  const raw = detail.columns;
  if (Array.isArray(raw)) {
    for (const column of raw) {
      if (typeof column.name !== "string") continue;
      columns[column.name] = Array.isArray(column.tasks) ? column.tasks : [];
    }
  } else if (raw && typeof raw === "object") {
    for (const [name, tasks] of Object.entries(raw)) {
      columns[name] = Array.isArray(tasks) ? tasks : [];
    }
  }
  return { slug, columns };
}

async function fetchAttention(): Promise<AttentionSummary> {
  const { fetchJSON } = await import("@/lib/api");
  const list = await fetchJSON<KanbanBoardListResponse>(
    "/api/plugins/kanban/boards",
  );
  const boards = (list.boards ?? []).filter(
    (board): board is { slug: string } => typeof board.slug === "string",
  );
  const settled = await Promise.allSettled(
    boards.map(async (board) => {
      const detail = await fetchJSON<KanbanBoardResponse>(
        `/api/plugins/kanban/board?board=${encodeURIComponent(board.slug)}&include_archived=false`,
      );
      return normalizeBoard(board.slug, detail);
    }),
  );
  const fulfilled = settled
    .filter(
      (result): result is PromiseFulfilledResult<AttentionBoard> =>
        result.status === "fulfilled",
    )
    .map((result) => result.value);
  return aggregateAttention(fulfilled);
}

/**
 * Poll the kanban plugin every 30 s (and on window focus) for the bot
 * attention counts. Any network failure collapses to empty so the page never
 * breaks because the kanban plugin is absent or the backend is down.
 */
export function useAttention(): AttentionSummary {
  const [summary, setSummary] = useState<AttentionSummary>(EMPTY_ATTENTION);
  const cancelled = useRef(false);
  const inFlight = useRef(false);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const next = await fetchAttention();
      if (!cancelled.current) setSummary(next);
    } catch {
      if (!cancelled.current) setSummary(EMPTY_ATTENTION);
    } finally {
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    cancelled.current = false;
    const kick = () => void refresh();
    const initial = window.setTimeout(kick, 0);

    const timer = window.setInterval(kick, POLL_MS);
    window.addEventListener("focus", kick);

    return () => {
      cancelled.current = true;
      window.clearTimeout(initial);
      window.clearInterval(timer);
      window.removeEventListener("focus", kick);
    };
  }, [refresh]);

  return summary;
}
