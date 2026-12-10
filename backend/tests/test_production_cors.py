from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_production_cors_allows_only_configured_portal_origin(monkeypatch) -> None:
    allowed_origin = "https://nomi-supplier-portal.vercel.app"
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(app_env="production", cors_origins=[allowed_origin]),
    )

    with TestClient(create_app()) as client:
        allowed = client.options(
            "/api/v1/health",
            headers={
                "Origin": allowed_origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization,x-upload-token",
            },
        )
        assert allowed.status_code == 200
        assert allowed.headers["access-control-allow-origin"] == allowed_origin
        assert "x-upload-token" in allowed.headers["access-control-allow-headers"].lower()
        assert "access-control-allow-credentials" not in allowed.headers

        denied = client.options(
            "/api/v1/health",
            headers={
                "Origin": "https://attacker.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert denied.status_code == 400
        assert "access-control-allow-origin" not in denied.headers


def test_production_cors_is_not_enabled_without_an_explicit_allowlist(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(app_env="production", cors_origins=[]),
    )

    with TestClient(create_app()) as client:
        response = client.options(
            "/api/v1/health",
            headers={
                "Origin": "https://nomi-supplier-portal.vercel.app",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in response.headers
