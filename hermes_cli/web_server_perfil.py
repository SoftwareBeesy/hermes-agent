"""Menu profile (``admin``/``dev``) for the dashboard.

The profile is a single server-side switch: ``dev`` hides a fixed set of
configuration pages from the SPA and refuses the matching admin APIs with 403.
``admin`` (the default) is pass-through. Read from
``HERMES_DASHBOARD_PERFIL_MENU`` first, then ``dashboard.perfil_menu``.
"""

from __future__ import annotations

from typing import Iterable

DEV_MENU = "dev"
ADMIN_MENU = "admin"

# Pages the dev profile must not open; matched on a path-segment boundary so
# ``/config/advanced`` is denied while ``/configuration`` is not.
DEV_PAGE_DENY: tuple[str, ...] = (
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
)

# Admin APIs backed by the pages above. Public/read-only dashboard endpoints
# (``/api/dashboard/*``) are deliberately absent: the SPA needs them in both
# profiles.
DEV_API_DENY_PREFIXES: tuple[str, ...] = (
    "/api/config",
    "/api/env",
    "/api/mcp",
    "/api/skills",
    "/api/gateway/restart",
    "/api/system",
    "/api/plugins",
    "/api/pairing",
    "/api/channels",
    "/api/webhooks",
    "/api/files",
    "/api/logs",
)


def normalize_menu(value: object) -> str:
    """``dev`` only for the literal value (trimmed, case-insensitive); else ``admin``."""
    if isinstance(value, str) and value.strip().lower() == DEV_MENU:
        return DEV_MENU
    return ADMIN_MENU


def perfil_menu() -> str:
    """The active dashboard menu profile.

    Env wins when non-empty; otherwise ``dashboard.perfil_menu`` from
    ``config.yaml``; otherwise ``admin``. A malformed config never raises.
    """
    import os

    override = os.environ.get(  # health: allow HX002 -- env override is part of the perfil_menu contract; config.yaml remains the default
        "HERMES_DASHBOARD_PERFIL_MENU"
    )
    if override and override.strip():
        return normalize_menu(override)

    try:
        from hermes_cli.config_effective import load_user_config_effective

        # Effective user+managed config, no DEFAULT_CONFIG merge and no root-scope
        # bind: ``load_config`` here would create ``$HOME/.hermes`` on every request
        # (it binds the root scope), and an absent key is already ``admin``.
        dashboard = load_user_config_effective(backup=False).get("dashboard") or {}
        return normalize_menu(dashboard.get("perfil_menu"))
    except Exception:  # health: allow BLE001 -- a bad config must not break the dashboard
        return ADMIN_MENU


def _denied(path: str, prefixes: Iterable[str]) -> bool:
    for prefix in prefixes:
        if path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def is_dev_page_denied(path: str) -> bool:
    return _denied(path, DEV_PAGE_DENY)


def is_dev_api_denied(path: str) -> bool:
    return _denied(path, DEV_API_DENY_PREFIXES)


class PerfilGateMiddleware:
    """ASGI gate: 403 for the dev profile's denied pages and admin APIs.

    Registered before the auth middleware so the auth middleware runs first
    (Starlette runs the last-added middleware outermost): a missing session
    token still yields 401, never 403.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http" or perfil_menu() != DEV_MENU:
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or ""
        if path.startswith("/api/"):
            if is_dev_api_denied(path):
                await self._forbid(scope, receive, send, "API fora do perfil dev")
                return
        elif is_dev_page_denied(path):
            await self._forbid(scope, receive, send, "Página fora do perfil dev")
            return

        await self.app(scope, receive, send)

    async def _forbid(self, scope, receive, send, detail: str) -> None:
        from starlette.responses import JSONResponse

        response = JSONResponse(
            status_code=403,
            content={"detail": detail, "perfil_menu": DEV_MENU},
        )
        await response(scope, receive, send)
