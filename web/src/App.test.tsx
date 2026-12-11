// @vitest-environment jsdom
import { describe, it, expect } from "vitest";
import type { ComponentType } from "react";
import { buildNavItems, partitionSidebarNav } from "./App";
import type { PluginManifest } from "@/plugins";

const Icon: ComponentType<{ className?: string }> = () => null;

function nav(path: string, label: string) {
  return { path, label, icon: Icon };
}

// Core sidebar entries, in the order the app builds them: Chat first, Sessions
// last (see CHAT_NAV_ITEM + BUILTIN_NAV_REST in App.tsx).
const CORE = [
  nav("/chat", "Chat"),
  nav("/files", "Files"),
  nav("/analytics", "Analytics"),
  nav("/models", "Models"),
  nav("/logs", "Logs"),
  nav("/cron", "Cron"),
  nav("/skills", "Skills"),
  nav("/plugins", "Plugins"),
  nav("/mcp", "MCP"),
  nav("/channels", "Channels"),
  nav("/webhooks", "Webhooks"),
  nav("/pairing", "Pairing"),
  nav("/profiles", "Profiles"),
  nav("/config", "Config"),
  nav("/env", "Keys"),
  nav("/system", "System"),
  nav("/docs", "Documentation"),
  nav("/sessions", "Sessions"),
];

function manifest(
  name: string,
  label: string,
  path: string,
  position: string,
): PluginManifest {
  return {
    name,
    label,
    description: "",
    icon: "Star",
    version: "0.0.0",
    tab: { path, position },
    entry: "dist/index.js",
    has_api: false,
    source: "bundled",
  };
}

const MANIFESTS = [
  manifest("hermes-achievements", "Achievements", "/achievements", "after:analytics"),
  manifest("kanban", "Kanban", "/kanban", "after:profiles"),
];

const EXPECTED_PATHS = [
  "/chat",
  "/files",
  "/analytics",
  "/achievements",
  "/models",
  "/logs",
  "/cron",
  "/skills",
  "/plugins",
  "/mcp",
  "/channels",
  "/webhooks",
  "/pairing",
  "/profiles",
  "/kanban",
  "/config",
  "/env",
  "/system",
  "/docs",
  "/sessions",
];

describe("sidebar nav ordering", () => {
  it("keeps plugin items interleaved where buildNavItems placed them", () => {
    const items = buildNavItems(CORE, MANIFESTS);
    expect(items.map((item) => item.path)).toEqual(EXPECTED_PATHS);
  });

  it("returns one merged list in final order and Sessions stays last", () => {
    const { items } = partitionSidebarNav(CORE, MANIFESTS);
    expect(items.map((item) => item.path)).toEqual(EXPECTED_PATHS);
    expect(items.at(-1)?.path).toBe("/sessions");
  });

  it("marks plugin items without changing their position", () => {
    const { items } = partitionSidebarNav(CORE, MANIFESTS);
    const byPath = new Map(items.map((item) => [item.path, item]));
    expect(byPath.get("/achievements")?.plugin).toBe(true);
    expect(byPath.get("/kanban")?.plugin).toBe(true);
    expect(byPath.get("/analytics")?.plugin).toBeFalsy();
    expect(byPath.get("/sessions")?.plugin).toBeFalsy();
  });
});
