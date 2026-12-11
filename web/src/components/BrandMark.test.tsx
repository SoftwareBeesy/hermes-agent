// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { defaultTheme } from "@/themes/presets";
import type { DashboardTheme } from "@/themes";

const themeState = vi.hoisted(() => ({ theme: undefined as unknown }));

vi.mock("@/themes", () => ({
  useTheme: () => ({ theme: themeState.theme }),
}));

const { BrandMark, hasBrand, useBrandFavicon } = await import("./BrandMark");

function FaviconHarness() {
  useBrandFavicon(themeState.theme as DashboardTheme);
  return null;
}

const themeWith = (assets: DashboardTheme["assets"]): DashboardTheme => ({
  ...defaultTheme,
  name: `test-${assets?.logo ?? assets?.crest ?? "plain"}`,
  label: "Bee Bot",
  assets,
});

describe("hasBrand", () => {
  it("is false for a theme without a logo or crest", () => {
    expect(hasBrand(defaultTheme)).toBe(false);
  });

  it("is true when the theme declares a logo or crest", () => {
    expect(hasBrand(themeWith({ logo: "/logo.png" }))).toBe(true);
    expect(hasBrand(themeWith({ crest: "/crest.png" }))).toBe(true);
  });
});

describe("BrandMark rendering", () => {
  it("renders the theme logo with its label as alt text", () => {
    themeState.theme = themeWith({ logo: "/logo.png" });
    const html = renderToStaticMarkup(<BrandMark />);
    expect(html).toContain('data-brand-mark="logo"');
    expect(html).toContain('src="/logo.png"');
    expect(html).toContain('alt="Bee Bot"');
  });

  it("renders crest plus wordmark when only a crest is declared", () => {
    themeState.theme = themeWith({ crest: "/crest.png" });
    const html = renderToStaticMarkup(<BrandMark />);
    expect(html).toContain('data-brand-mark="crest"');
    expect(html).toContain('data-brand-mark="wordmark"');
    expect(html).toContain("Bee Bot");
  });

  it("renders nothing for a theme without assets", () => {
    themeState.theme = defaultTheme;
    expect(renderToStaticMarkup(<BrandMark />)).toBe("");
  });
});

describe("useBrandFavicon", () => {
  let root: Root | undefined;
  let container: HTMLDivElement;
  let link: HTMLLinkElement;

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    link = document.createElement("link");
    link.rel = "icon";
    link.setAttribute("href", "/favicon.ico");
    document.head.appendChild(link);
  });

  afterEach(() => {
    act(() => root?.unmount());
    root = undefined;
    container.remove();
    link.remove();
    themeState.theme = undefined;
  });

  it("points the favicon at the theme mark and restores it on removal", () => {
    themeState.theme = themeWith({ logo: "/logo.png" });
    act(() => {
      root = createRoot(container);
      root.render(<FaviconHarness />);
    });
    expect(link.getAttribute("href")).toBe("/logo.png");

    themeState.theme = themeWith({});
    act(() => root?.render(<FaviconHarness />));
    expect(link.getAttribute("href")).toBe("/favicon.ico");
  });
});
