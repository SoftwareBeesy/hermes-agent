/**
 * WCAG 2.x contrast maths for the attention badge palettes.
 *
 * The badge does not improvise its fallback text colour from
 * `--color-foreground` any more: every default theme defines designed
 * `--bb-*-fg` / `--bb-*-bg` pairs. These helpers let the tests prove the
 * resulting ratios instead of only asserting that the tokens exist.
 */

export interface Rgb {
  r: number;
  g: number;
  b: number;
}

export interface AttentionPair {
  fg: string;
  bg: string;
}

export interface AttentionPalette {
  warning: AttentionPair;
  danger: AttentionPair;
}

export type AttentionPaletteName = "light" | "dark";

const HEX = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i;

/** Parse `#rgb` / `#rrggbb` (leading `#` optional) into 0-255 sRGB channels. */
export function parseHexColor(color: string): Rgb {
  const match = HEX.exec(color.trim());
  if (!match) throw new Error(`Invalid hex colour: ${color}`);
  const hex = match[1];
  const expanded =
    hex.length === 3
      ? hex
          .split("")
          .map((digit) => digit + digit)
          .join("")
      : hex;
  return {
    r: parseInt(expanded.slice(0, 2), 16),
    g: parseInt(expanded.slice(2, 4), 16),
    b: parseInt(expanded.slice(4, 6), 16),
  };
}

/** sRGB transfer function: gamma-encoded channel → linear light. */
function linearChannel(channel: number): number {
  const c = channel / 255;
  return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}

/** Relative luminance per WCAG 2.x. */
export function relativeLuminance(color: string): number {
  const { r, g, b } = parseHexColor(color);
  return (
    0.2126 * linearChannel(r) +
    0.7152 * linearChannel(g) +
    0.0722 * linearChannel(b)
  );
}

/** Contrast ratio between two colours, always ≥ 1. */
export function contrastRatio(a: string, b: string): number {
  const la = relativeLuminance(a);
  const lb = relativeLuminance(b);
  const lighter = Math.max(la, lb);
  const darker = Math.min(la, lb);
  return (lighter + 0.05) / (darker + 0.05);
}

/** Light default theme (`nous-blue`): AA-proven pairs from the brand report. */
const LIGHT_PALETTE: AttentionPalette = {
  warning: { fg: "#9A5B0F", bg: "#FDF3E4" },
  danger: { fg: "#B42F2F", bg: "#FBEAEA" },
};

/** Dark default theme (`default`, Hermes Teal): AA-proven brand pairs. */
const DARK_PALETTE: AttentionPalette = {
  warning: { fg: "#F2B35B", bg: "#33240C" },
  danger: { fg: "#F28B8B", bg: "#3A1717" },
};

/** Tokens defined in `index.css` for the two default Hermes themes. */
export const DEFAULT_ATTENTION_PALETTES: Record<
  AttentionPaletteName,
  AttentionPalette
> = {
  light: LIGHT_PALETTE,
  dark: DARK_PALETTE,
};

/** The brand theme ships the same AA-proven pairs on both backgrounds. */
export const BRAND_ATTENTION_PALETTES: Record<
  AttentionPaletteName,
  AttentionPalette
> = {
  light: LIGHT_PALETTE,
  dark: DARK_PALETTE,
};
