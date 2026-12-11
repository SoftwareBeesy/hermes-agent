import type { Translations } from "@/i18n/types";

/** PT-BR labels for the brand shell's sidebar, keyed by route path. */
export const BRAND_NAV_LABELS: Record<string, string> = {
  "/chat": "Conversa",
  "/profiles": "Bots",
  "/kanban": "Tarefas",
  "/cron": "Agenda",
  "/models": "Modelos",
  "/logs": "Logs",
  "/plugins": "Plugins",
  "/mcp": "MCP",
  "/channels": "Canais",
  "/webhooks": "Webhooks",
  "/pairing": "Pareamento",
  "/env": "Chaves",
  "/system": "Sistema",
  "/docs": "Documentação",
  "/sessions": "Sessões",
  "/files": "Arquivos",
  "/skills": "Habilidades",
  "/config": "Configuração",
  "/analytics": "Análise",
};

/** Always-visible items, in display order. */
export const BRAND_NAV_PRIMARY_PATHS = [
  "/chat",
  "/profiles",
  "/kanban",
  "/cron",
];

/** Items inside the collapsed "Avançado" group, in display order. */
export const BRAND_NAV_ADVANCED_PATHS = [
  "/models",
  "/logs",
  "/plugins",
  "/mcp",
  "/channels",
  "/webhooks",
  "/pairing",
  "/env",
  "/system",
  "/docs",
  "/sessions",
  "/files",
  "/skills",
  "/config",
  "/analytics",
];

interface BrandNavItem {
  path: string;
  label: string;
  labelKey?: string;
}

/**
 * Resolve a nav item's visible label. The brand shell prefers its own PT-BR
 * route label over the locale string (`Chat` → `Conversa`), while a plain
 * theme keeps resolving from the locale exactly as before.
 */
export function brandNavLabel(
  item: BrandNavItem,
  brand: boolean,
  t: Pick<Translations, "app">,
): string {
  const localized = item.labelKey
    ? (((t.app.nav as Record<string, string>)[item.labelKey]) ?? item.label)
    : item.label;
  return brand ? (BRAND_NAV_LABELS[item.path] ?? localized) : localized;
}

/**
 * Split the resolved sidebar into the brand shell's primary items and the
 * collapsed "Avançado" group. Pure and stable: every input item lands in
 * exactly one output list, order follows the path tables, and an unknown
 * path (a new plugin) is appended to the end of `advanced` in input order.
 */
export function partitionBrandNav<T extends BrandNavItem>(
  items: T[],
): { primary: T[]; advanced: T[] } {
  const byPath = new Map(items.map((item) => [item.path, item]));
  const primaryPaths = new Set(BRAND_NAV_PRIMARY_PATHS);
  const advancedPaths = new Set(BRAND_NAV_ADVANCED_PATHS);

  const labelled = (item: T): T =>
    BRAND_NAV_LABELS[item.path]
      ? { ...item, label: BRAND_NAV_LABELS[item.path] }
      : item;

  const primary: T[] = [];
  for (const path of BRAND_NAV_PRIMARY_PATHS) {
    const item = byPath.get(path);
    if (item) primary.push(labelled(item));
  }

  const advanced: T[] = [];
  for (const path of BRAND_NAV_ADVANCED_PATHS) {
    const item = byPath.get(path);
    if (item) advanced.push(labelled(item));
  }

  for (const item of items) {
    if (!primaryPaths.has(item.path) && !advancedPaths.has(item.path)) {
      advanced.push(labelled(item));
    }
  }

  return { primary, advanced };
}
