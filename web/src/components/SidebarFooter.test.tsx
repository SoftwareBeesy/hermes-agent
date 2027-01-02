import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { defaultTheme } from "@/themes/presets";
import type { DashboardTheme } from "@/themes";
import type { StatusResponse } from "@/lib/api";
import { registerSlot, unregisterPluginSlots } from "@/plugins";

const themeState = vi.hoisted(() => ({ theme: undefined as unknown }));

vi.mock("@/themes", () => ({
  useTheme: () => ({ theme: themeState.theme }),
}));

vi.mock("@/i18n", () => ({
  useI18n: () => ({
    t: { app: { footer: { org: "Nous Research" } } },
  }),
}));

const { SidebarFooter } = await import("./SidebarFooter");

const brandTheme: DashboardTheme = {
  ...defaultTheme,
  name: "bee-bot",
  label: "Bee.Bot",
  assets: { crest: "/crest.png" },
};

const status = { version: "0.23.5" } as unknown as StatusResponse;

describe("SidebarFooter brand shell", () => {
  it("shows the Bee.Bot version, drops the Nous link and keeps the footer-right slot with a brand theme", () => {
    registerSlot("test-footer", "footer-right", () => (
      <span data-testid="plugin-footer">plugin footer</span>
    ));
    try {
      themeState.theme = brandTheme;
      const html = renderToStaticMarkup(<SidebarFooter status={status} />);

      expect(html).toContain("Bee.Bot v0.23.5");
      expect(html).toContain('data-brand-footer="version"');
      expect(html).not.toMatch(/nousresearch/i);
      expect(html).toContain('data-testid="plugin-footer"');
    } finally {
      unregisterPluginSlots("test-footer");
    }
  });

  it("keeps the version and the Nous Research link for a plain theme", () => {
    themeState.theme = defaultTheme;
    const html = renderToStaticMarkup(<SidebarFooter status={status} />);

    expect(html).toContain("v0.23.5");
    expect(html).toMatch(/href="https:\/\/nousresearch\.com"/);
    expect(html).toContain("Nous Research");
  });
});
