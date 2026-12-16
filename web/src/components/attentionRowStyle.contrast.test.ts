import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import {
  attentionRowStyle,
  DANGER_BG,
  DANGER_FG,
  WARNING_BG,
  WARNING_FG,
  type AttentionState,
} from "./AttentionBadge";

const AA = 4.5;

type RGB = [number, number, number];

const css = readFileSync(
  fileURLToPath(new URL("../index.css", import.meta.url)),
  "utf8",
);

/** Split on a separator only at paren depth zero. */
function splitTopLevel(input: string, separator = ","): string[] {
  const parts: string[] = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < input.length; i += 1) {
    const char = input[i];
    if (char === "(") depth += 1;
    else if (char === ")") depth -= 1;
    else if (char === separator && depth === 0) {
      parts.push(input.slice(start, i));
      start = i + 1;
    }
  }
  parts.push(input.slice(start));
  return parts;
}

/** Inner text of `name(...)`, rejecting unbalanced or trailing garbage. */
function callBody(value: string, name: string): string {
  const prefix = `${name}(`;
  if (!value.startsWith(prefix) || !value.endsWith(")")) {
    throw new Error(`Unsupported colour expression: ${value}`);
  }
  const inner = value.slice(prefix.length, -1);
  if (splitTopLevel(inner).length === 0) {
    throw new Error(`Empty ${name}() in colour expression: ${value}`);
  }
  return inner;
}

/**
 * Resolve only the colour forms this code path actually uses: `#RRGGBB`,
 * `var(--name[, fallback])` and `color-mix(in srgb, A p%, B)`. Anything else
 * throws so the test can never pass by silently ignoring an expression.
 */
function resolveColor(value: string, vars: Record<string, string>): RGB {
  const expression = value.trim();

  const hex = /^#([0-9a-fA-F]{6})$/.exec(expression);
  if (hex) {
    const digits = hex[1];
    return [0, 2, 4].map(
      (offset) => parseInt(digits.slice(offset, offset + 2), 16),
    ) as RGB;
  }

  // `transparent` is only reachable through the alpha-1 `--midground` token;
  // at 100% of the other colour it contributes nothing to the blend.
  if (expression === "transparent") return [0, 0, 0];

  if (/^var\(/.test(expression)) {
    const parts = splitTopLevel(callBody(expression, "var"));
    const name = parts[0].trim();
    if (!/^--[\w-]+$/.test(name)) {
      throw new Error(`Invalid CSS variable name in colour: ${expression}`);
    }
    if (Object.hasOwn(vars, name)) return resolveColor(vars[name], vars);
    if (parts.length > 1) return resolveColor(parts.slice(1).join(","), vars);
    throw new Error(`Unresolved CSS variable ${name} (no fallback)`);
  }

  if (/^color-mix\(/.test(expression)) {
    const parts = splitTopLevel(callBody(expression, "color-mix"));
    if (parts.length !== 3 || !/^in\s+srgb$/i.test(parts[0].trim())) {
      throw new Error(`Unsupported color-mix syntax: ${expression}`);
    }
    const first = /^(.+?)\s+([\d.]+)%$/.exec(parts[1].trim());
    if (!first) {
      throw new Error(`color-mix needs a percentage: ${expression}`);
    }
    const percentage = Number.parseFloat(first[2]);
    if (!Number.isFinite(percentage) || percentage < 0 || percentage > 100) {
      throw new Error(`color-mix percentage out of range: ${expression}`);
    }
    const a = resolveColor(first[1], vars);
    const b = resolveColor(parts[2].trim(), vars);
    const weight = percentage / 100;
    return a.map((channel, index) =>
      Math.round(channel * weight + b[index] * (1 - weight)),
    ) as RGB;
  }

  throw new Error(`Unsupported colour expression: ${value}`);
}

/** WCAG 2.1 relative luminance of an sRGB triple. */
function relativeLuminance([r, g, b]: RGB): number {
  const channels = [r, g, b].map((value) => {
    const channel = value / 255;
    return channel <= 0.03928
      ? channel / 12.92
      : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}

/** WCAG contrast ratio between two resolved colours (1–21). */
function contrast(a: RGB, b: RGB): number {
  const first = relativeLuminance(a);
  const second = relativeLuminance(b);
  const [hi, lo] = first >= second ? [first, second] : [second, first];
  return (hi + 0.05) / (lo + 0.05);
}

/** Every `--token: value;` declaration shipped in `index.css`. */
function indexTokens(): Record<string, string> {
  const tokens: Record<string, string> = {};
  const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const match of withoutComments.matchAll(/(--[\w-]+)\s*:\s*([^;{}]+);/g)) {
    tokens[match[1]] = match[2].trim();
  }
  return tokens;
}

interface ThemeFixture {
  name: string;
  overrides: Record<string, string>;
}

// `kit/dashboard-themes/beebot*.yaml` colourOverrides, plus the tokens the
// `:root`/`@theme inline` blocks in `index.css` already provide for Hermes.
const THEMES: ThemeFixture[] = [
  { name: "hermes (padrão)", overrides: {} },
  {
    name: "beebot (claro)",
    overrides: {
      "--color-card": "#F7F7F8",
      "--color-card-foreground": "#232629",
      "--color-warning": "#9A5B0F",
      "--color-destructive": "#B42F2F",
      "--color-success": "#1F7A4D",
      "--background-base": "#FFFFFF",
      "--midground": "#232629",
    },
  },
  {
    name: "beebot-escuro",
    overrides: {
      "--color-card": "#232629",
      "--color-card-foreground": "#F7F7F8",
      "--color-warning": "#F2B35B",
      "--color-destructive": "#F28B8B",
      "--color-success": "#5FD39A",
      "--background-base": "#16181A",
      "--midground": "#F7F7F8",
    },
  },
];

const STATES: AttentionState[] = ["failed", "waiting", undefined];

describe("attention row contrast", () => {
  const base = indexTokens();

  for (const theme of THEMES) {
    const vars: Record<string, string> = { ...base, ...theme.overrides };

    for (const state of STATES) {
      it(`${theme.name} ${String(state)} keeps card text and gateway label AA`, () => {
        const style = attentionRowStyle(state);
        const bg = resolveColor(
          style?.backgroundColor ?? "var(--background-base)",
          vars,
        );
        const fg = resolveColor(
          style?.color ?? "var(--midground)",
          vars,
        );

        expect(
          contrast(fg, bg),
          `${theme.name} ${String(state)} texto`,
        ).toBeGreaterThanOrEqual(AA);
        expect(
          contrast(resolveColor("var(--color-success)", vars), bg),
          `${theme.name} ${String(state)} rótulo do gateway`,
        ).toBeGreaterThanOrEqual(AA);
      });
    }

    it(`${theme.name} keeps the badge pairs without regression`, () => {
      expect(
        contrast(
          resolveColor(DANGER_FG, vars),
          resolveColor(DANGER_BG, vars),
        ),
      ).toBeGreaterThanOrEqual(6.7);
      expect(
        contrast(
          resolveColor(WARNING_FG, vars),
          resolveColor(WARNING_BG, vars),
        ),
      ).toBeGreaterThanOrEqual(8.1);
    });
  }
});
