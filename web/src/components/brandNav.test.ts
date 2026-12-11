import { describe, expect, it } from "vitest";

import {
  BRAND_NAV_ADMIN_TOP_PATHS,
  BRAND_NAV_AGENDA_PATHS,
  BRAND_NAV_DEV_TOP_PATHS,
  BRAND_NAV_GEAR_PATHS,
  BRAND_NAV_LABELS,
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

// The real LAB sidebar set (production surfaces + config pages + bundled
// plugins), in the order the app hands it to the nav partition.
const LAB: TestItem[] = [
  item("/chat", "Chat"),
  item("/files", "Files"),
  item("/analytics", "Analytics"),
  item("/models", "Models"),
  item("/logs", "Logs"),
  item("/cron", "Cron"),
  item("/skills", "Skills"),
  item("/kanban", "Kanban"),
  item("/suites", "Suites"),
  item("/na-mesa", "Na mesa"),
  item("/ondas", "Ondas"),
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

const DEV_CONFIG_PATHS = [
  "/models",
  "/logs",
  "/plugins",
  "/mcp",
  "/channels",
  "/webhooks",
  "/pairing",
  "/env",
  "/system",
  "/files",
  "/skills",
  "/config",
  "/analytics",
  "/sessions",
  "/docs",
];

describe("BRAND_NAV path tables", () => {
  it("exposes the admin, dev, agenda and gear order", () => {
    expect(BRAND_NAV_ADMIN_TOP_PATHS).toEqual([
      "/profiles",
      "/na-mesa",
      "/kanban",
      "/ondas",
      "/suites",
    ]);
    expect(BRAND_NAV_DEV_TOP_PATHS).toEqual([
      "/chat",
      "/profiles",
      "/suites",
      "/kanban",
      "/na-mesa",
      "/ondas",
    ]);
    expect(BRAND_NAV_AGENDA_PATHS).toEqual(["/cron", "/modo-foco"]);
    expect(BRAND_NAV_GEAR_PATHS).toContain("/chat");
    expect(BRAND_NAV_GEAR_PATHS).toContain("/config");
  });

  it("labels the new menu entries", () => {
    expect(BRAND_NAV_LABELS["/na-mesa"]).toBe("Na mesa");
    expect(BRAND_NAV_LABELS["/ondas"]).toBe("Ondas");
    expect(BRAND_NAV_LABELS["/modo-foco"]).toBe("Foco");
    expect(BRAND_NAV_LABELS["/suites"]).toBe("Suítes");
  });
});

describe("partitionBrandNav", () => {
  it("puts the admin top items in order with PT-BR labels", () => {
    const { top } = partitionBrandNav(LAB);

    expect(top.map((entry) => entry.path)).toEqual([
      "/profiles",
      "/na-mesa",
      "/kanban",
      "/ondas",
      "/suites",
    ]);
    expect(top.map((entry) => entry.label)).toEqual([
      "Bots",
      "Na mesa",
      "Tarefas",
      "Ondas",
      "Suítes",
    ]);
  });

  it("includes /suites in the admin top only when the item exists", () => {
    const withoutSuites = LAB.filter((entry) => entry.path !== "/suites");
    const withSuites = partitionBrandNav(LAB).top.map((entry) => entry.path);
    const without = partitionBrandNav(withoutSuites).top.map((entry) => entry.path);

    expect(withSuites).toContain("/suites");
    expect(without).not.toContain("/suites");
    expect(without).toEqual(withSuites.filter((path) => path !== "/suites"));
  });

  it("starts the admin gear with /chat", () => {
    const { gear } = partitionBrandNav(LAB);

    expect(gear[0]?.path).toBe("/chat");
  });

  it("uses the dev top order and no gear", () => {
    const { top, gear } = partitionBrandNav(LAB, "dev");

    expect(top.map((entry) => entry.path)).toEqual([
      "/chat",
      "/profiles",
      "/suites",
      "/kanban",
      "/na-mesa",
      "/ondas",
    ]);
    expect(top.map((entry) => entry.label)).toEqual([
      "Conversa",
      "Bots",
      "Suítes",
      "Tarefas",
      "Na mesa",
      "Ondas",
    ]);
    expect(gear).toEqual([]);
  });

  it("keeps the agenda group in both profiles", () => {
    const admin = partitionBrandNav(LAB);
    const dev = partitionBrandNav(LAB, "dev");

    expect(admin.agenda.map((entry) => entry.path)).toEqual(["/cron"]);
    expect(dev.agenda.map((entry) => entry.path)).toEqual(["/cron"]);
  });

  it("hides every config page from the dev menu", () => {
    const { top, agenda, gear } = partitionBrandNav(LAB, "dev");
    const visible = [...top, ...agenda, ...gear].map((entry) => entry.path);

    for (const hidden of DEV_CONFIG_PATHS) {
      expect(visible).not.toContain(hidden);
    }
  });

  it("orders the admin gear group and includes /chat", () => {
    const { gear } = partitionBrandNav(LAB);
    const gearPaths = gear.map((entry) => entry.path);

    expect(gearPaths.slice(0, BRAND_NAV_GEAR_PATHS.length)).toEqual(
      BRAND_NAV_GEAR_PATHS.filter((path) => LAB.some((entry) => entry.path === path)),
    );
    expect(gearPaths).toContain("/chat");
    expect(gear.map((entry) => entry.label)).toContain("Configuração");
  });

  it("keeps every admin input item exactly once (same cardinality and paths)", () => {
    const { top, agenda, gear } = partitionBrandNav(LAB);
    const outputPaths = [...top, ...agenda, ...gear].map((entry) => entry.path);

    expect(outputPaths).toHaveLength(LAB.length);
    expect([...outputPaths].sort()).toEqual(LAB.map((entry) => entry.path).sort());
    expect(new Set(outputPaths).size).toBe(outputPaths.length);
  });

  it("keeps labelKey untouched", () => {
    const input: TestItem[] = [
      { path: "/chat", label: "Chat", labelKey: "chat" },
      { path: "/models", label: "Models", labelKey: "models" },
    ];
    const { gear } = partitionBrandNav(input);

    expect(gear[0]).toMatchObject({ path: "/chat", label: "Conversa", labelKey: "chat" });
    expect(gear[1]).toMatchObject({ path: "/models", label: "Modelos", labelKey: "models" });
  });

  it("drops a missing item without breaking the order", () => {
    const withoutKanban = LAB.filter((entry) => entry.path !== "/kanban");
    const { top } = partitionBrandNav(withoutKanban, "dev");

    expect(top.map((entry) => entry.path)).toEqual([
      "/chat",
      "/profiles",
      "/suites",
      "/na-mesa",
      "/ondas",
    ]);
  });

  it("appends an unknown admin plugin path to the gear", () => {
    const withPlugin = [...LAB, item("/achievements", "Achievements")];
    const { gear } = partitionBrandNav(withPlugin);

    expect(gear.at(-1)?.path).toBe("/achievements");
    expect(gear.at(-1)?.label).toBe("Achievements");
  });

  it("drops an unknown dev plugin path", () => {
    const withPlugin = [...LAB, item("/achievements", "Achievements")];
    const all = [
      ...partitionBrandNav(withPlugin, "dev").top,
      ...partitionBrandNav(withPlugin, "dev").agenda,
      ...partitionBrandNav(withPlugin, "dev").gear,
    ];

    expect(all.map((entry) => entry.path)).not.toContain("/achievements");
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
