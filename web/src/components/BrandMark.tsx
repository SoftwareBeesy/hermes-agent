import { useEffect } from "react";
import { useTheme } from "@/themes";
import type { DashboardTheme } from "@/themes";

export interface BrandMarkProps {
  /** `compact` is used in the mobile header where horizontal space is tight. */
  variant?: "default" | "compact";
}

/** Whether the theme declares a brand mark to render. The shell keeps its
 *  stock `Hermes / Agent` wordmark when this is false. */
export const hasBrand = (theme: DashboardTheme): boolean =>
  Boolean(theme.assets?.logo || theme.assets?.crest);

const FAVICON_SELECTOR = 'link[rel="icon"]';

/**
 * Point the tab favicon at the theme's brand mark, restoring the original
 * `href` when the active theme declares none. Runs on every theme switch so
 * a runtime theme change is reflected without a reload.
 */
export function useBrandFavicon(theme: DashboardTheme): void {
  useEffect(() => {
    if (typeof document === "undefined") return;
    const link = document.querySelector<HTMLLinkElement>(FAVICON_SELECTOR);
    if (!link) return;
    const mark = theme.assets?.logo ?? theme.assets?.crest;
    if (mark) {
      if (link.dataset.brandFaviconOriginal === undefined) {
        link.dataset.brandFaviconOriginal =
          link.getAttribute("href") ?? link.href;
      }
      link.setAttribute("href", mark);
    } else if (link.dataset.brandFaviconOriginal !== undefined) {
      link.setAttribute("href", link.dataset.brandFaviconOriginal);
      delete link.dataset.brandFaviconOriginal;
    }
  }, [theme.name, theme.assets?.logo, theme.assets?.crest]);
}

/**
 * Theme-driven brand mark for the sidebar / mobile header. Renders the theme
 * logo when declared, else a crest plus the theme wordmark, else nothing so
 * the caller can fall back to the stock shell text.
 */
export function BrandMark({ variant = "default" }: BrandMarkProps) {
  const { theme } = useTheme();

  const wordmarkClass =
    variant === "compact"
      ? "truncate text-base font-semibold leading-none"
      : "text-[1.125rem] font-semibold leading-none";

  if (theme.assets?.logo) {
    return (
      <img
        src={theme.assets.logo}
        alt={theme.label}
        className="h-7 w-auto"
        data-brand-mark="logo"
      />
    );
  }

  if (theme.assets?.crest) {
    return (
      <>
        <img
          src={theme.assets.crest}
          alt=""
          aria-hidden
          className="h-7 w-7"
          data-brand-mark="crest"
        />
        <span
          className={wordmarkClass}
          style={{ fontFamily: "var(--theme-font-display, inherit)" }}
          data-brand-mark="wordmark"
        >
          {theme.label}
        </span>
      </>
    );
  }

  return null;
}
