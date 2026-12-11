import type { Translations } from "@/i18n/types";
import type { PerfilMenu } from "@/lib/perfil";

/** PT-BR labels for the brand shell's sidebar, keyed by route path. */
export const BRAND_NAV_LABELS: Record<string, string> = {
  "/chat": "Conversa",
  "/profiles": "Bots",
  "/suites": "Suítes",
  "/kanban": "Tarefas",
  "/cron": "Agenda",
  "/na-mesa": "Na mesa",
  "/ondas": "Ondas",
  "/modo-foco": "Foco",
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

/** Admin top group, in display order. `/suites` is omitted until the page exists. */
export const BRAND_NAV_ADMIN_TOP_PATHS = [
  "/profiles",
  "/na-mesa",
  "/kanban",
  "/ondas",
  "/suites",
];

/** Dev top group: production surfaces only, no config pages. */
export const BRAND_NAV_DEV_TOP_PATHS = [
  "/chat",
  "/profiles",
  "/suites",
  "/kanban",
  "/na-mesa",
  "/ondas",
];

/** Second, lighter group under the top items. */
export const BRAND_NAV_AGENDA_PATHS = ["/cron", "/modo-foco"];

/** Admin-only configuration group, collapsed behind the gear. */
export const BRAND_NAV_GEAR_PATHS = [
  "/chat",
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
 * Split the resolved sidebar into the brand shell's three groups.
 *
 * Admin puts `/chat` and the config pages behind the gear; dev keeps a short
 * top menu plus agenda and renders no gear at all. Order follows the path
 * tables; an unknown admin path (a plugin) is appended to `gear` in input
 * order, while an unknown dev path is dropped.
 */
export function partitionBrandNav<T extends BrandNavItem>(
  items: T[],
  perfil: PerfilMenu = "admin",
): { top: T[]; agenda: T[]; gear: T[] } {
  const byPath = new Map(items.map((item) => [item.path, item]));
  const topPaths = perfil === "dev" ? BRAND_NAV_DEV_TOP_PATHS : BRAND_NAV_ADMIN_TOP_PATHS;

  const labelled = (item: T): T =>
    BRAND_NAV_LABELS[item.path]
      ? { ...item, label: BRAND_NAV_LABELS[item.path] }
      : item;

  const collect = (paths: readonly string[]): T[] => {
    const out: T[] = [];
    for (const path of paths) {
      const item = byPath.get(path);
      if (item) out.push(labelled(item));
    }
    return out;
  };

  const top = collect(topPaths);
  const agenda = collect(BRAND_NAV_AGENDA_PATHS);
  const gear = perfil === "dev" ? [] : collect(BRAND_NAV_GEAR_PATHS);

  if (perfil !== "dev") {
    const known = new Set<string>([
      ...topPaths,
      ...BRAND_NAV_AGENDA_PATHS,
      ...BRAND_NAV_GEAR_PATHS,
    ]);
    for (const item of items) {
      if (!known.has(item.path)) gear.push(labelled(item));
    }
  }

  return { top, agenda, gear };
}

/** Brand shell renames the profiles page header to "Bots"; plain theme keeps `fallback`. */
export function profilesHeading(brand: boolean, fallback: string): string {
  return brand ? "Bots" : fallback;
}

/**
 * Brand shell defaults to Portuguese only when the user never picked a locale
 * (no stored choice). Once a choice exists, it always wins.
 */
export function brandLocaleDefault(
  brand: boolean,
  stored: string | null,
): "pt" | null {
  return brand && stored == null ? "pt" : null;
}
