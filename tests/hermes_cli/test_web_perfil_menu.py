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


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/api/config"),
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
    ],
)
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
    assert not is_dev_page_denied("/configuration")
    assert is_dev_api_denied("/api/config")
    assert not is_dev_api_denied("/api/configuration")
    assert normalize_menu(" DEV ") == "dev"
    assert normalize_menu("Admin") == "admin"
    assert normalize_menu(None) == "admin"
