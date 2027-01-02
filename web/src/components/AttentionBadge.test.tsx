import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import {
  AttentionBadge,
  DANGER_BG,
  DANGER_FG,
  WARNING_BG,
  WARNING_FG,
} from "./AttentionBadge";

vi.mock("@/i18n", () => ({
  useI18n: () => ({
    t: {
      attention: {
        waiting: "{count} pendente(s) esperando você",
        failed: "{count} falha(s)",
        waitingShort: "{count} esperando você",
        failedShort: "{count} falhou",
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

describe("AttentionBadge fallback colours", () => {
  it("uses foreground text with the danger border when no --bb-* token exists", () => {
    const style = badgeStyle("failed");

    expect(style).toContain("color:var(--bb-danger,var(--color-foreground))");
    expect(style).toContain(
      "border:1pxsolidvar(--bb-danger,var(--color-destructive))",
    );
    expect(style).not.toContain("color:var(--bb-danger,var(--color-destructive))");
    expect(style).toContain("background-color:var(--bb-danger-bg,color-mix");
  });

  it("uses foreground text with the warning border when no --bb-* token exists", () => {
    const style = badgeStyle("waiting");

    expect(style).toContain("color:var(--bb-warning,var(--color-foreground))");
    expect(style).toContain(
      "border:1pxsolidvar(--bb-warning,var(--color-warning))",
    );
    expect(style).not.toContain("color:var(--bb-warning,var(--color-warning))");
  });

  it("lets a defined --bb-danger token win over the foreground fallback", () => {
    const style = badgeStyle("failed");

    // The token is the first argument of every `var()` pair, so a theme that
    // defines --bb-danger overrides both the text and the border fallback.
    expect(style).toContain("color:var(--bb-danger,");
    expect(style).toContain("border:1pxsolidvar(--bb-danger,");
  });

  it("keeps the icon, count and aria-label visible alongside the colour", () => {
    const html = renderToStaticMarkup(<AttentionBadge waiting={0} failed={2} />);

    expect(html).toContain("2 falha(s)");
    expect(html).toContain("aria-label=\"2 falha(s)\"");
    expect(html).toContain("<span>2</span>");
  });

  it("renders the same DOM as before when showLabel is absent", () => {
    const html = renderToStaticMarkup(<AttentionBadge waiting={4} failed={0} />);

    expect(html).toContain("<span>4</span>");
    expect(html).not.toContain(">4 esperando você<");
    expect(html).not.toContain("title=");
  });

  it("adds the short label and tooltip when showLabel is set", () => {
    const html = renderToStaticMarkup(
      <AttentionBadge waiting={4} failed={0} showLabel />,
    );

    expect(html).toContain("4 esperando você");
    expect(html).toContain('title="4 esperando você"');
    expect(html).toContain('aria-label="4 pendente(s) esperando você"');
  });

  it("uses the failed short label and tooltip when showLabel is set", () => {
    const html = renderToStaticMarkup(
      <AttentionBadge waiting={0} failed={4} showLabel />,
    );

    expect(html).toContain("4 falhou");
    expect(html).toContain('title="4 falhou"');
    expect(html).toContain('aria-label="4 falha(s)"');
  });
});

describe("AttentionBadge exported styles", () => {
  it("routes text and border through the --bb-warning token", () => {
    expect(WARNING_FG).toMatch(
      /^var\(--bb-warning,\s*var\(--color-foreground\)\)$/,
    );
    expect(WARNING_BG.startsWith("var(--bb-warning-bg")).toBe(true);
  });

  it("routes text and border through the --bb-danger token", () => {
    expect(DANGER_FG).toMatch(
      /^var\(--bb-danger,\s*var\(--color-foreground\)\)$/,
    );
    expect(DANGER_BG.startsWith("var(--bb-danger-bg")).toBe(true);
  });
});
