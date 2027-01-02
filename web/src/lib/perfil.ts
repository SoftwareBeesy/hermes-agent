export type PerfilMenu = "admin" | "dev";

/**
 * `"dev"` only for the literal value (trimmed, case-insensitive); anything
 * else — including missing or malformed data — falls back to `"admin"`.
 */
export function parsePerfilMenu(value: unknown): PerfilMenu {
  if (typeof value === "string" && value.trim().toLowerCase() === "dev") {
    return "dev";
  }
  return "admin";
}

/** Reads `dashboard.perfil_menu` from the `/api/status` payload. */
export function perfilMenuFromStatus(status: unknown): PerfilMenu {
  if (status && typeof status === "object") {
    const dashboard = (status as { dashboard?: unknown }).dashboard;
    if (dashboard && typeof dashboard === "object") {
      return parsePerfilMenu((dashboard as { perfil_menu?: unknown }).perfil_menu);
    }
  }
  return "admin";
}

/** Pages the dev profile must not open (mirrors the server gate). */
export const DEV_HIDDEN_PATHS = [
  "/config",
  "/env",
  "/logs",
  "/files",
  "/analytics",
  "/models",
  "/skills",
  "/plugins",
  "/mcp",
  "/pairing",
  "/channels",
  "/webhooks",
  "/system",
  "/sessions",
  "/docs",
] as const;

function normalizePath(path: string): string {
  const trimmed = path.replace(/\/+$/, "");
  return trimmed === "" ? "/" : trimmed;
}

/** True when the profile may render the route. Admin allows everything. */
export function perfilAllowsPath(perfil: PerfilMenu, path: string): boolean {
  if (perfil === "admin") return true;
  const normalized = normalizePath(path);
  return !DEV_HIDDEN_PATHS.some(
    (denied) => normalized === denied || normalized.startsWith(`${denied}/`),
  );
}
