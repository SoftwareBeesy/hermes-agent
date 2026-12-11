import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { AttentionBadge } from "./AttentionBadge";

vi.mock("@/i18n", () => ({
  useI18n: () => ({
    t: {
      attention: {
        waiting: "{count} pending, waiting for you",
        failed: "{count} failure(s)",
      },
    },
  }),
}));

/** Style attribute of the badge with the given data attribute, whitespace-free. */
function badgeStyle(state: "waiting" | "failed"): string {
  const html = renderToStaticMarkup(<AttentionBadge waiting={2} failed={2} />);
  const tag = new RegExp(`<span[^>]*data-attention-badge="${state}"[^>]*>`).exec(
    html,
  )?.[0];
  const style = tag?.match(/style="([^"]*)"/)?.[1] ?? "";
  return style.replace(/\s+/g, "");
}

describe("AttentionBadge palette tokens", () => {
  it("reads the designed danger tokens for text, background and border", () => {
    const style = badgeStyle("failed");

    expect(style).toContain("color:var(--bb-danger-fg,var(--color-foreground))");
    expect(style).toContain("background-color:var(--bb-danger-bg,color-mix");
    expect(style).toContain(
      "border:1pxsolidvar(--bb-danger-fg,var(--bb-danger,var(--color-destructive)))",
    );
    // No semantics-colour text fallback: the designed fg pair owns the text.
    expect(style).not.toContain("color:var(--bb-danger,var(--color-destructive))");
  });

  it("reads the designed warning tokens for text, background and border", () => {
    const style = badgeStyle("waiting");

    expect(style).toContain("color:var(--bb-warning-fg,var(--color-foreground))");
    expect(style).toContain("background-color:var(--bb-warning-bg,color-mix");
    expect(style).toContain(
      "border:1pxsolidvar(--bb-warning-fg,var(--bb-warning,var(--color-warning)))",
    );
    expect(style).not.toContain("color:var(--bb-warning,var(--color-warning))");
  });

  it("keeps the --bb-* token as the first argument of every var()", () => {
    for (const state of ["waiting", "failed"] as const) {
      const style = badgeStyle(state);
      expect(style).toContain("color:var(--bb-");
      expect(style).toContain("background-color:var(--bb-");
      expect(style).toContain("border:1pxsolidvar(--bb-");
    }
  });

  it("keeps the icon, count and aria-label visible alongside the colour", () => {
    const html = renderToStaticMarkup(<AttentionBadge waiting={0} failed={2} />);

    expect(html).toContain("2 failure(s)");
    expect(html).toContain("aria-label=\"2 failure(s)\"");
    expect(html).toContain("<span>2</span>");
  });
});
