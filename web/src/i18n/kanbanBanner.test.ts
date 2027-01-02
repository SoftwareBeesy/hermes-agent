import { describe, expect, it } from "vitest";

import { en } from "./en";
import { pt } from "./pt";

describe("kanban attention banner copy", () => {
  it("passes the task count through {n} in both languages", () => {
    expect(pt.kanban.tasksNeedAttention).toContain("{n}");
    expect(en.kanban.tasksNeedAttention).toContain("{n}");
  });

  it("keeps the singular copy plain (no count placeholder)", () => {
    expect(pt.kanban.taskNeedsAttention).not.toContain("{n}");
    expect(en.kanban.taskNeedsAttention).not.toContain("{n}");
  });
});

describe("attention badge short labels", () => {
  it("keeps the {count} placeholder in both languages", () => {
    expect(pt.attention?.waitingShort).toContain("{count}");
    expect(pt.attention?.failedShort).toContain("{count}");
    expect(en.attention?.waitingShort).toContain("{count}");
    expect(en.attention?.failedShort).toContain("{count}");
  });
});
