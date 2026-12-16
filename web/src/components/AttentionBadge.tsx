import type { CSSProperties } from "react";
import { Clock, TriangleAlert } from "lucide-react";
import { useI18n } from "@/i18n";
import { cn } from "@/lib/utils";

export type AttentionState = "waiting" | "failed" | undefined;

export interface AttentionBadgeProps {
  waiting: number;
  failed: number;
  size?: "sm" | "default";
  /** Add a short text label and tooltip alongside the count (brand shell). */
  showLabel?: boolean;
}

export const WARNING_BG =
  "var(--bb-warning-bg, color-mix(in srgb, var(--color-warning) 14%, transparent))";
// Theme tokens win when defined. Without them the fallback text/icon is the
// neutral foreground, the pair that passes WCAG AA on both default themes
// regardless of the harsher semantic hue.
export const WARNING_FG = "var(--bb-warning, var(--color-foreground))";
export const DANGER_BG =
  "var(--bb-danger-bg, color-mix(in srgb, var(--color-destructive) 14%, transparent))";
export const DANGER_FG = "var(--bb-danger, var(--color-foreground))";
// Keep the colour signal in the border when the text falls back to foreground.
export const WARNING_BORDER = "1px solid var(--bb-warning, var(--color-warning))";
export const DANGER_BORDER = "1px solid var(--bb-danger, var(--color-destructive))";

/** Failure dominates when a card is both waiting and failed. */
export function attentionState(
  waiting: number,
  failed: number,
): AttentionState {
  if (failed > 0) return "failed";
  if (waiting > 0) return "waiting";
  return undefined;
}

// Superfície do cartão: o card do próprio tema, tingido de leve pela cor do
// estado, com o cardForeground do tema como texto — o par que todo tema já
// garante. --bb-*-bg são fundo de SELO (par escuro dos --bb-* claros) e não
// valem como superfície de cartão: no tema claro dão 1.05:1 com #232629.
export const ROW_WARNING_BG =
  "color-mix(in srgb, var(--color-warning) 4%, var(--color-card))";
export const ROW_DANGER_BG =
  "color-mix(in srgb, var(--color-destructive) 4%, var(--color-card))";
export const ROW_FG = "var(--color-card-foreground)";

/** Row surface colour for a bot that has waiting/failed cards. */
export function attentionRowStyle(
  state: AttentionState,
): CSSProperties | undefined {
  if (state === "failed")
    return {
      backgroundColor: ROW_DANGER_BG,
      color: ROW_FG,
      borderColor: "var(--color-destructive)",
    };
  if (state === "waiting")
    return {
      backgroundColor: ROW_WARNING_BG,
      color: ROW_FG,
      borderColor: "var(--color-warning)",
    };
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
  showLabel = false,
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
  const waitingShort = (
    t.attention?.waitingShort ?? "{count} waiting for you"
  ).replace("{count}", String(waiting));
  const failedShort = (t.attention?.failedShort ?? "{count} failed").replace(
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
          title={showLabel ? waitingShort : undefined}
        >
          <Clock className={icon} aria-hidden />
          <span>{waiting}</span>
          {showLabel && <span>{waitingShort}</span>}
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
          title={showLabel ? failedShort : undefined}
        >
          <TriangleAlert className={icon} aria-hidden />
          <span>{failed}</span>
          {showLabel && <span>{failedShort}</span>}
        </span>
      )}
    </span>
  );
}
