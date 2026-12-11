import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import { contrastRatio } from "./contrast";

const AA = 4.5;

describe("attention badge contrast pairs", () => {
  // Default pair guaranteed by `:root` in `web/src/index.css`. AA over the
  // badge's own opaque background on any default theme.
  it("default warning pair is AA", () => {
    expect(contrastRatio("#F2B35B", "#33240C")).toBeGreaterThanOrEqual(AA);
  });

  it("default danger pair is AA", () => {
    expect(contrastRatio("#F28B8B", "#3A1717")).toBeGreaterThanOrEqual(AA);
  });

  // Brand theme fixture (`RELATORIO-CONTRASTE.md`): the beebot customCSS
  // writes these inline on <html>, so the brand pair must stay AA too.
  it("brand warning pair is AA", () => {
    expect(contrastRatio("#9A5B0F", "#FDF3E4")).toBeGreaterThanOrEqual(AA);
  });

  it("brand danger pair is AA", () => {
    expect(contrastRatio("#B42F2F", "#FBEAEA")).toBeGreaterThanOrEqual(AA);
  });
});

describe("index.css badge palette", () => {
  const css = readFileSync(
    fileURLToPath(new URL("../index.css", import.meta.url)),
    "utf8",
  );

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
