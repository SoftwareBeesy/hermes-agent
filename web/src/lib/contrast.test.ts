import { describe, expect, it } from "vitest";

import {
  BRAND_ATTENTION_PALETTES,
  contrastRatio,
  DEFAULT_ATTENTION_PALETTES,
  relativeLuminance,
  type AttentionPalette,
} from "./contrast";

const AA_FLOOR = 4.5;

const PALETTES: [string, AttentionPalette][] = [
  ["default light", DEFAULT_ATTENTION_PALETTES.light],
  ["default dark", DEFAULT_ATTENTION_PALETTES.dark],
  ["brand light", BRAND_ATTENTION_PALETTES.light],
  ["brand dark", BRAND_ATTENTION_PALETTES.dark],
];

describe("contrastRatio", () => {
  it("returns 21:1 for black on white and 1:1 for a colour on itself", () => {
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 2);
    expect(contrastRatio("#9A5B0F", "#9A5B0F")).toBeCloseTo(1, 5);
  });

  it("orders luminance from black to white", () => {
    expect(relativeLuminance("#000000")).toBeCloseTo(0, 5);
    expect(relativeLuminance("#ffffff")).toBeCloseTo(1, 5);
    expect(relativeLuminance("#808080")).toBeGreaterThan(0);
    expect(relativeLuminance("#808080")).toBeLessThan(1);
  });
});

describe("attention badge palettes", () => {
  it.each(PALETTES)(
    "%s clears WCAG AA (>= 4.5:1) for warning and danger",
    (_name, palette) => {
      const warning = contrastRatio(palette.warning.fg, palette.warning.bg);
      const danger = contrastRatio(palette.danger.fg, palette.danger.bg);

      expect(warning).toBeGreaterThanOrEqual(AA_FLOOR);
      expect(danger).toBeGreaterThanOrEqual(AA_FLOOR);
    },
  );

  it("reproduces the ratios measured in the brand report", () => {
    const light = DEFAULT_ATTENTION_PALETTES.light;
    const dark = DEFAULT_ATTENTION_PALETTES.dark;

    expect(contrastRatio(light.warning.fg, light.warning.bg)).toBeCloseTo(4.93, 2);
    expect(contrastRatio(light.danger.fg, light.danger.bg)).toBeCloseTo(5.33, 2);
    expect(contrastRatio(dark.warning.fg, dark.warning.bg)).toBeCloseTo(8.13, 2);
    expect(contrastRatio(dark.danger.fg, dark.danger.bg)).toBeCloseTo(6.72, 2);
  });
});
