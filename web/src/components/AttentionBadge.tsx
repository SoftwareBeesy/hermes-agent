import type { CSSProperties } from "react";
import { Clock, TriangleAlert } from "lucide-react";
import { useI18n } from "@/i18n";
import { cn } from "@/lib/utils";

export type AttentionState = "waiting" | "failed" | undefined;

export interface AttentionBadgeProps {
  waiting: number;
  failed: number;
  size?: "sm" | "default";
}

const WARNING_BG =
  "var(--bb-warning-bg, color-mix(in srgb, var(--color-warning) 14%, transparent))";
// Default themes define the designed `--bb-*-fg`/`-bg` pairs in index.css;
// `--color-foreground` is only the last-resort fallback for themes that
// define neither pair. A theme (e.g. the brand one) that defines its own
// tokens wins because the token is always the first `var()` argument.
const WARNING_FG = "var(--bb-warning-fg, var(--color-foreground))";
const DANGER_BG =
  "var(--bb-danger-bg, color-mix(in srgb, var(--color-destructive) 14%, transparent))";
const DANGER_FG = "var(--bb-danger-fg, var(--color-foreground))";
// The border keeps the colour signal with the designed foreground token,
// then the brand's base token, before the semantic hue.
const WARNING_BORDER =
  "1px solid var(--bb-warning-fg, var(--bb-warning, var(--color-warning)))";
const DANGER_BORDER =
  "1px solid var(--bb-danger-fg, var(--bb-danger, var(--color-destructive)))";

/** Failure dominates when a card is both waiting and failed. */
export function attentionState(
  waiting: number,
  failed: number,
): AttentionState {
  if (failed > 0) return "failed";
  if (waiting > 0) return "waiting";
  return undefined;
}

/** Row surface colour for a bot that has waiting/failed cards. */
export function attentionRowStyle(
  state: AttentionState,
): CSSProperties | undefined {
  if (state === "failed") return { backgroundColor: DANGER_BG };
  if (state === "waiting") return { backgroundColor: WARNING_BG };
  return undefined;
}

/**
 * Compact waiting/failed counters. Colour is never the only signal: the
 * number is always visible and the i18n `aria-label` spells it out.
 */
export function AttentionBadge({
  waiting,
  failed,
  size = "default",
}: AttentionBadgeProps) {
  const { t } = useI18n();
  if (waiting <= 0 && failed <= 0) return null;

  const shell = cn(
    "inline-flex items-center gap-1 rounded-full font-medium",
    size === "sm" ? "px-1.5 py-0.5 text-[0.65rem]" : "px-2 py-0.5 text-xs",
  );
  const icon = size === "sm" ? "h-3 w-3" : "h-3.5 w-3.5";

  const waitingLabel = (
    t.attention?.waiting ?? "{count} pending, waiting for you"
  ).replace("{count}", String(waiting));
  const failedLabel = (t.attention?.failed ?? "{count} failure(s)").replace(
    "{count}",
    String(failed),
  );

  return (
    <span className="inline-flex items-center gap-1">
      {waiting > 0 && (
        <span
          data-attention-badge="waiting"
          className={shell}
          style={{
            backgroundColor: WARNING_BG,
            color: WARNING_FG,
            border: WARNING_BORDER,
          }}
          aria-label={waitingLabel}
        >
          <Clock className={icon} aria-hidden />
          <span>{waiting}</span>
        </span>
      )}
      {failed > 0 && (
        <span
          data-attention-badge="failed"
          className={shell}
          style={{
            backgroundColor: DANGER_BG,
            color: DANGER_FG,
            border: DANGER_BORDER,
          }}
          aria-label={failedLabel}
        >
          <TriangleAlert className={icon} aria-hidden />
          <span>{failed}</span>
        </span>
      )}
    </span>
  );
}
