import { describe, expect, it } from "vitest";

import {
  BRAND_NAV_ADVANCED_PATHS,
  BRAND_NAV_LABELS,
  BRAND_NAV_PRIMARY_PATHS,
  brandLocaleDefault,
  partitionBrandNav,
  profilesHeading,
} from "./brandNav";

interface TestItem {
  path: string;
  label: string;
  labelKey?: string;
  icon?: string;
  plugin?: boolean;
}

const item = (path: string, label = path): TestItem => ({ path, label });

// The real LAB sidebar set (built-ins + bundled plugins), in the order the
// app hands it to the nav partition.
const LAB: TestItem[] = [
  item("/chat", "Chat"),
  item("/files", "Files"),
  item("/analytics", "Analytics"),
  item("/models", "Models"),
  item("/logs", "Logs"),
  item("/cron", "Cron"),
  item("/skills", "Skills"),
  item("/kanban", "Kanban"),
  item("/plugins", "Plugins"),
  item("/mcp", "MCP"),
  item("/channels", "Channels"),
  item("/webhooks", "Webhooks"),
  item("/pairing", "Pairing"),
  item("/profiles", "Profiles"),
  item("/config", "Config"),
  item("/env", "Keys"),
  item("/system", "System"),
  item("/docs", "Documentation"),
  item("/sessions", "Sessions"),
];

const ADVANCED_PATHS = [
  "/models",
  "/logs",
  "/plugins",
  "/mcp",
  "/channels",
  "/webhooks",
  "/pairing",
  "/env",
  "/system",
  "/docs",
  "/sessions",
  "/files",
  "/skills",
  "/config",
  "/analytics",
];

describe("BRAND_NAV path tables", () => {
  it("exposes the documented primary and advanced order", () => {
    expect(BRAND_NAV_PRIMARY_PATHS).toEqual([
      "/chat",
      "/profiles",
      "/suites",
      "/kanban",
      "/cron",
    ]);
    expect(BRAND_NAV_ADVANCED_PATHS).toEqual(ADVANCED_PATHS);
  });

  it("labels the reserved /suites route as Suítes", () => {
    expect(BRAND_NAV_LABELS["/suites"]).toBe("Suítes");
  });
});

describe("partitionBrandNav", () => {
  it("puts the four primary items first, in the documented order and labels", () => {
    const { primary } = partitionBrandNav(LAB);

    expect(primary.map((entry) => entry.path)).toEqual([
      "/chat",
      "/profiles",
      "/kanban",
      "/cron",
    ]);
    expect(primary.map((entry) => entry.label)).toEqual([
      "Conversa",
      "Bots",
      "Tarefas",
      "Agenda",
    ]);
  });

  it("places a present /suites between Bots and Tarefas", () => {
    const withSuites = [...LAB, item("/suites", "Suites")];
    const { primary } = partitionBrandNav(withSuites);

    expect(primary.map((entry) => entry.path)).toEqual([
      "/chat",
      "/profiles",
      "/suites",
      "/kanban",
      "/cron",
    ]);
    expect(primary.map((entry) => entry.label)).toEqual([
      "Conversa",
      "Bots",
      "Suítes",
      "Tarefas",
      "Agenda",
    ]);
  });

  it("omits the missing /suites route, leaving the four primary items", () => {
    const { primary } = partitionBrandNav(LAB);
    expect(primary).toHaveLength(4);
    expect(primary.some((entry) => entry.path === "/suites")).toBe(false);
  });

  it("orders the advanced group in the 15 documented positions", () => {    const { advanced } = partitionBrandNav(LAB);

    expect(advanced.map((entry) => entry.path)).toEqual(ADVANCED_PATHS);
    expect(advanced.map((entry) => entry.label)).toEqual(
      ADVANCED_PATHS.map((path) => BRAND_NAV_LABELS[path]),
    );
  });

  it("keeps every input item exactly once (same cardinality and paths)", () => {
    const { primary, advanced } = partitionBrandNav(LAB);
    const outputPaths = [...primary, ...advanced].map((entry) => entry.path);

    expect(outputPaths).toHaveLength(LAB.length);
    expect([...outputPaths].sort()).toEqual(LAB.map((entry) => entry.path).sort());
    expect(new Set(outputPaths).size).toBe(outputPaths.length);
  });

  it("keeps labelKey untouched", () => {
    const input: TestItem[] = [
      { path: "/chat", label: "Chat", labelKey: "chat" },
      { path: "/models", label: "Models", labelKey: "models" },
    ];
    const { primary, advanced } = partitionBrandNav(input);

    expect(primary[0]).toMatchObject({ path: "/chat", label: "Conversa", labelKey: "chat" });
    expect(advanced[0]).toMatchObject({ path: "/models", label: "Modelos", labelKey: "models" });
  });

  it("drops a missing plugin item without breaking the primary order", () => {
    const withoutKanban = LAB.filter((entry) => entry.path !== "/kanban");
    const { primary } = partitionBrandNav(withoutKanban);

    expect(primary.map((entry) => entry.path)).toEqual([
      "/chat",
      "/profiles",
      "/cron",
    ]);
    expect(primary).toHaveLength(3);
  });

  it("appends an unknown plugin path to the end of advanced", () => {
    const withPlugin = [...LAB, item("/achievements", "Achievements")];
    const { advanced } = partitionBrandNav(withPlugin);

    expect(advanced.at(-1)?.path).toBe("/achievements");
    expect(advanced.at(-1)?.label).toBe("Achievements");
    expect(advanced).toHaveLength(ADVANCED_PATHS.length + 1);
  });
});

describe("profilesHeading", () => {
  it("uses Bots in the brand shell", () => {
    expect(profilesHeading(true, "Perfis")).toBe("Bots");
  });

  it("keeps the fallback without a brand", () => {
    expect(profilesHeading(false, "Perfis")).toBe("Perfis");
  });
});

describe("brandLocaleDefault", () => {
  it("defaults to pt for the brand shell when no locale was chosen", () => {
    expect(brandLocaleDefault(true, null)).toBe("pt");
  });

  it("respects an existing stored choice", () => {
    expect(brandLocaleDefault(true, "en")).toBeNull();
  });

  it("never picks a default without a brand", () => {
    expect(brandLocaleDefault(false, null)).toBeNull();
    expect(brandLocaleDefault(false, "pt")).toBeNull();
  });
});
