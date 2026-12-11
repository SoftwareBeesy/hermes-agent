"""Menu profile (``admin``/``dev``) gate: server pages, admin APIs and /api/status."""

import pytest


def _client():
    try:
        from starlette.testclient import TestClient
    except ImportError:
        pytest.skip("fastapi/starlette not installed")
    from hermes_cli.web_server import app, _SESSION_HEADER_NAME, _SESSION_TOKEN

    client = TestClient(app)
    client.headers[_SESSION_HEADER_NAME] = _SESSION_TOKEN
    return client


def _gate_only_client(menu, monkeypatch):
    """Wrap a stub 200 app in the gate.

    Used for the admin pass-through matrix so ``POST /api/gateway/restart`` and
    the config writers are never dispatched for real: only the gate decision is
    under test.
    """
    try:
        from starlette.applications import Starlette
        from starlette.responses import JSONResponse
        from starlette.routing import Route
        from starlette.testclient import TestClient
    except ImportError:
        pytest.skip("fastapi/starlette not installed")
    from hermes_cli.web_server_perfil import PerfilGateMiddleware

    monkeypatch.setenv("HERMES_DASHBOARD_PERFIL_MENU", menu)

    async def ok(request):
        return JSONResponse({"ok": True})

    inner = Starlette(
        routes=[
            Route(
                "/{path:path}",
                ok,
                methods=["GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS"],
            )
        ]
    )
    return TestClient(PerfilGateMiddleware(inner))


def _write_config(text: str) -> None:
    from hermes_constants import get_hermes_home

    (get_hermes_home() / "config.yaml").write_text(text, encoding="utf-8")


def test_admin_is_the_default_profile():
    client = _client()

    status = client.get("/api/status")
    assert status.status_code == 200
    assert status.json()["dashboard"]["perfil_menu"] == "admin"
    assert client.get("/config").status_code != 403
    assert client.get("/api/config").status_code == 200


def test_env_selects_dev_and_denies_pages_and_admin_apis(monkeypatch):
    monkeypatch.setenv("HERMES_DASHBOARD_PERFIL_MENU", "dev")
    client = _client()

    status = client.get("/api/status")
    assert status.status_code == 200
    assert status.json()["dashboard"]["perfil_menu"] == "dev"

    assert client.get("/config").status_code == 403
    assert client.get("/env/advanced").status_code == 403
    assert client.put("/api/config", json={}).status_code == 403
    assert client.put("/api/env", json={"key": "A", "value": "1"}).status_code == 403


def test_config_value_selects_dev():
    _write_config("dashboard:\n  perfil_menu: dev\n")
    client = _client()

    assert client.get("/api/status").json()["dashboard"]["perfil_menu"] == "dev"
    assert client.get("/system").status_code == 403


def test_env_overrides_config(monkeypatch):
    _write_config("dashboard:\n  perfil_menu: admin\n")
    monkeypatch.setenv("HERMES_DASHBOARD_PERFIL_MENU", "dev")
    client = _client()

    assert client.get("/api/status").json()["dashboard"]["perfil_menu"] == "dev"
    assert client.get("/logs").status_code == 403


# Config surfaces the dev must never reach, on the method the SPA/API uses.
DEV_DENIED_APIS = [
    ("put", "/api/config"),
    ("put", "/api/env"),
    ("get", "/api/mcp/servers"),
    ("get", "/api/skills"),
    ("post", "/api/gateway/restart"),
    ("get", "/api/system"),
    ("get", "/api/pairing"),
    ("get", "/api/channels"),
    ("get", "/api/webhooks"),
    ("get", "/api/files"),
    ("get", "/api/logs"),
    ("get", "/api/credentials/pool"),
    ("get", "/api/messaging/platforms"),
    ("post", "/api/model/set"),
    ("get", "/api/gateway-connections"),
    ("post", "/api/dashboard/plugins/rescan"),
]


@pytest.mark.parametrize("method,path", DEV_DENIED_APIS)
def test_dev_denies_the_admin_api_matrix(monkeypatch, method, path):
    monkeypatch.setenv("HERMES_DASHBOARD_PERFIL_MENU", "dev")
    client = _client()

    response = client.request(method.upper(), path)
    assert response.status_code == 403


def test_dev_keeps_chat_profiles_and_public_dashboard_endpoints(monkeypatch):
    monkeypatch.setenv("HERMES_DASHBOARD_PERFIL_MENU", "dev")
    client = _client()

    assert client.get("/chat").status_code != 403
    assert client.get("/profiles").status_code != 403
    assert client.get("/kanban").status_code != 403
    assert client.get("/cron").status_code != 403
    assert client.get("/api/dashboard/plugins").status_code == 200
    assert client.get("/api/status").status_code == 200


def test_dev_keeps_plugin_apps_and_read_only_surfaces(monkeypatch):
    monkeypatch.setenv("HERMES_DASHBOARD_PERFIL_MENU", "dev")
    client = _client()

    # The plugin apps (Na mesa, Suítes, Ondas, Foco) live under /api/plugins/*.
    assert client.get("/api/plugins/na-mesa/manifest").status_code != 403
    # The dev reads the plugin list, it just cannot manage it (see below).
    assert client.get("/api/dashboard/plugins").status_code != 403
    # Sessions API stays; the sessions PAGE is config (denied below).
    assert client.get("/api/sessions").status_code != 403
    # The SPA's api.getConfig() must keep working to read show_token_analytics.
    config = client.get("/api/config")
    assert config.status_code == 200
    assert client.get("/api/status").json()["dashboard"]["perfil_menu"] == "dev"


def test_dev_denies_plugin_management_mutations_only(monkeypatch):
    monkeypatch.setenv("HERMES_DASHBOARD_PERFIL_MENU", "dev")
    client = _client()

    assert client.get("/api/dashboard/plugins").status_code != 403
    assert client.post("/api/dashboard/plugins/rescan").status_code == 403


def test_dev_denies_sessions_and_docs_pages(monkeypatch):
    monkeypatch.setenv("HERMES_DASHBOARD_PERFIL_MENU", "dev")
    client = _client()

    assert client.get("/sessions").status_code == 403
    assert client.get("/docs").status_code == 403
    assert client.get("/api/sessions").status_code != 403


def test_admin_gate_is_pass_through_for_the_same_matrix(monkeypatch):
    """Admin sends every path through to the downstream app (never 403)."""
    client = _gate_only_client("admin", monkeypatch)

    cases = [
        *DEV_DENIED_APIS,
        ("get", "/api/config"),
        ("get", "/api/plugins/na-mesa/manifest"),
        ("get", "/api/dashboard/plugins"),
        ("get", "/api/sessions"),
        ("get", "/sessions"),
        ("get", "/docs"),
    ]
    for method, path in cases:
        assert client.request(method.upper(), path).status_code != 403, (method, path)


def test_auth_still_wins_over_the_profile_gate(monkeypatch):
    monkeypatch.setenv("HERMES_DASHBOARD_PERFIL_MENU", "dev")
    try:
        from starlette.testclient import TestClient
    except ImportError:
        pytest.skip("fastapi/starlette not installed")
    from hermes_cli.web_server import app

    client = TestClient(app)
    assert client.get("/api/config").status_code == 401


def test_path_segment_boundaries_do_not_over_match():
    from hermes_cli.web_server_perfil import (
        is_dev_api_denied,
        is_dev_page_denied,
        normalize_menu,
    )

    assert is_dev_page_denied("/config")
    assert is_dev_page_denied("/config/advanced")
    assert is_dev_page_denied("/sessions")
    assert is_dev_page_denied("/docs")
    assert not is_dev_page_denied("/configuration")
    # GET /api/config (exact) is the one read exception; everything else denies.
    assert not is_dev_api_denied("/api/config")
    assert is_dev_api_denied("/api/config", "PUT")
    assert is_dev_api_denied("/api/config/schema")
    assert is_dev_api_denied("/api/config/defaults", "GET")
    assert not is_dev_api_denied("/api/configuration")
    # Plugin apps stay open; only plugin management mutations are denied.
    assert not is_dev_api_denied("/api/plugins/na-mesa/manifest")
    assert not is_dev_api_denied("/api/dashboard/plugins", "GET")
    assert is_dev_api_denied("/api/dashboard/plugins", "POST")
    assert is_dev_api_denied("/api/dashboard/plugins/rescan", "POST")
    assert normalize_menu(" DEV ") == "dev"
    assert normalize_menu("Admin") == "admin"
    assert normalize_menu(None) == "admin"
