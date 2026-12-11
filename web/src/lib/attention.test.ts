import { describe, expect, it } from "vitest";

import {
  aggregateAttention,
  EMPTY_ATTENTION,
  severityAtOrAbove,
  type AttentionBoard,
  type AttentionTask,
} from "./attention";

const task = (overrides: Partial<AttentionTask>): AttentionTask => ({
  status: "todo",
  assignee: "bee",
  ...overrides,
});

const board = (
  slug: string,
  tasks: AttentionTask[],
): AttentionBoard => ({
  slug,
  columns: { todo: tasks },
});

describe("severityAtOrAbove", () => {
  it("walks the backend ladder warning < error < critical", () => {
    expect(severityAtOrAbove("warning", "warning")).toBe(true);
    expect(severityAtOrAbove("warning", "error")).toBe(false);
    expect(severityAtOrAbove("error", "error")).toBe(true);
    expect(severityAtOrAbove("error", "critical")).toBe(false);
    expect(severityAtOrAbove("critical", "error")).toBe(true);
    expect(severityAtOrAbove("critical", "critical")).toBe(true);
  });

  it("treats unknown, absent or null severity as below any threshold", () => {
    expect(severityAtOrAbove("fatal", "error")).toBe(false);
    expect(severityAtOrAbove(undefined, "error")).toBe(false);
    expect(severityAtOrAbove(null, "error")).toBe(false);
  });
});

describe("aggregateAttention", () => {
  it("counts waiting tasks per assignee and in total", () => {
    const summary = aggregateAttention([
      board("a", [
        task({ status: "blocked", assignee: "bee" }),
        task({ status: "triage", assignee: "bee" }),
        task({ status: "todo", assignee: "bee" }),
      ]),
      board("b", [task({ status: "blocked", assignee: "honey" })]),
    ]);

    expect(summary.totals).toEqual({ waiting: 3, failed: 0 });
    expect(summary.byAssignee.bee).toEqual({ waiting: 2, failed: 0 });
    expect(summary.byAssignee.honey).toEqual({ waiting: 1, failed: 0 });
  });

  it("counts failures from error severity and known failure kinds", () => {
    const summary = aggregateAttention([
      board("a", [
        task({ status: "running", warnings: { highest_severity: "error" } }),
        task({ status: "running", warnings: { kinds: { stale_running: 1 } } }),
        task({
          status: "review",
          warnings: { kinds: ["repeated_failures", "other"] },
        }),
        task({ status: "todo", warnings: { highest_severity: "warning" } }),
        task({ status: "running" }),
      ]),
    ]);

    expect(summary.totals).toEqual({ waiting: 0, failed: 3 });
    expect(summary.byAssignee.bee).toEqual({ waiting: 0, failed: 3 });
  });

  it("counts a blocked, failing task in both buckets but ignores terminals", () => {
    const summary = aggregateAttention([
      board("a", [
        task({
          status: "blocked",
          assignee: "bee",
          warnings: { highest_severity: "error" },
        }),
        task({ status: "done", warnings: { highest_severity: "error" } }),
        task({
          status: "archived",
          warnings: { kinds: { repeated_crashes: 1 } },
        }),
      ]),
    ]);

    expect(summary.totals).toEqual({ waiting: 1, failed: 1 });
    expect(summary.byAssignee.bee).toEqual({ waiting: 1, failed: 1 });
  });

  it("skips unassigned tasks for per-assignee buckets but keeps totals", () => {
    const summary = aggregateAttention([
      board("a", [
        task({ status: "blocked", assignee: null }),
        task({ status: "blocked", assignee: "  " }),
      ]),
    ]);

    expect(summary.totals).toEqual({ waiting: 2, failed: 0 });
    expect(summary.byAssignee).toEqual({});
  });

  it("returns the empty summary for no boards", () => {
    expect(aggregateAttention([])).toEqual(EMPTY_ATTENTION);
  });

  it("counts critical as a failure even without a known failure kind", () => {
    const summary = aggregateAttention([
      board("a", [
        task({ status: "running", warnings: { highest_severity: "critical" } }),
      ]),
    ]);

    expect(summary.totals).toEqual({ waiting: 0, failed: 1 });
  });

  it("counts error but not warning or unknown severity as failure", () => {
    const summary = aggregateAttention([
      board("a", [
        task({ status: "running", warnings: { highest_severity: "error" } }),
        task({ status: "running", warnings: { highest_severity: "warning" } }),
        task({ status: "running", warnings: { highest_severity: "fatal" } }),
        task({ status: "running", warnings: { highest_severity: null } }),
      ]),
    ]);

    expect(summary.totals).toEqual({ waiting: 0, failed: 1 });
  });
});
