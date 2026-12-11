import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import { contrastRatio } from "./contrast";

const AA = 4.5;

const css = readFileSync(
  fileURLToPath(new URL("../index.css", import.meta.url)),
  "utf8",
);

/** Value of a `--token: #RRGGBB` declaration inside any `:root` block. */
function rootToken(name: string): string {
  const rootBlocks = [...css.matchAll(/:root\s*\{([^}]*)\}/g)]
    .map((match) => match[1])
    .join("\n");
  const match = new RegExp(
    `--${name}:\\s*(#[0-9a-fA-F]{6})\\b`,
  ).exec(rootBlocks);
  if (!match) {
    throw new Error(
      `Could not find --${name} as a #RRGGBB value in a :root block of web/src/index.css`,
    );
  }
  return match[1];
}

describe("attention badge contrast pairs", () => {
  // Default pairs are parsed from the `:root` block in `web/src/index.css`, so
  // changing a token to a non-AA colour (e.g. `--bb-warning: #000000`) fails
  // here instead of only in a hard-coded fixture.
  it("default warning pair is AA", () => {
    expect(
      contrastRatio(rootToken("bb-warning"), rootToken("bb-warning-bg")),
    ).toBeGreaterThanOrEqual(AA);
  });

  it("default danger pair is AA", () => {
    expect(
      contrastRatio(rootToken("bb-danger"), rootToken("bb-danger-bg")),
    ).toBeGreaterThanOrEqual(AA);
  });

  // Brand theme fixture (`RELATORIO-CONTRASTE.md`): the beebot customCSS
  // writes these inline on <html>, so the brand pair must stay AA too.
  it("brand warning pair is AA", () => {
    expect(contrastRatio("#9A5B0F", "#FDF3E4")).toBeGreaterThanOrEqual(AA);
  });

  it("brand danger pair is AA", () => {
    expect(contrastRatio("#B42F2F", "#FBEAEA")).toBeGreaterThanOrEqual(AA);
  });

  // Regression guard for #56: this harsher warning hue on the brand cream
  // background must NOT be used as the brand text colour.
  it("rejects the #56 warning hue on the brand background", () => {
    expect(contrastRatio("#f2b35b", "#FDF3E4")).toBeLessThan(AA);
  });
});

describe("index.css badge palette", () => {
  it("declares the single --bb-* token family", () => {
    expect(css).toContain("--bb-warning:");
    expect(css).toContain("--bb-warning-bg:");
    expect(css).toContain("--bb-danger:");
    expect(css).toContain("--bb-danger-bg:");
  });

  it("does not ship the retired -fg family", () => {
    expect(css).not.toContain("--bb-warning-fg");
    expect(css).not.toContain("--bb-danger-fg");
  });

  it("does not theme by data-theme attribute", () => {
    expect(css).not.toContain("[data-theme");
  });
});
