from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.core.config import Settings
from app.main import create_app


def test_health_endpoint_reports_sqlite_and_unavailable_capabilities(tmp_path: Path) -> None:
    db_file = tmp_path / "test_health.db"
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        XRAY_MODEL_ENABLED=False,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["environment"] == "development"
    assert payload["database"] == {"status": "connected", "dialect": "sqlite"}
    assert payload["capabilities"] == {
        "xray_analysis": "unavailable",
        "movement_analysis": "unavailable",
        "outcome_forecasting": "unavailable",
    }
    assert payload["timestamp_utc"]


def test_development_cors_allows_localhost_and_rejects_external_origin(tmp_path: Path) -> None:
    db_file = tmp_path / "cors_dev.db"
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        allowed_res = client.get(
            "/api/v1/health",
            headers={"Origin": "http://localhost:5173"},
        )
        assert allowed_res.headers.get("access-control-allow-origin") == "http://localhost:5173"

        loopback_res = client.get(
            "/api/v1/health",
            headers={"Origin": "http://127.0.0.1:4173"},
        )
        assert loopback_res.headers.get("access-control-allow-origin") == "http://127.0.0.1:4173"

        blocked_res = client.get(
            "/api/v1/health",
            headers={"Origin": "https://untrusted.example.com"},
        )
        assert blocked_res.headers.get("access-control-allow-origin") is None


def test_production_cors_uses_explicit_allowlist_only(tmp_path: Path) -> None:
    db_file = tmp_path / "cors_prod.db"
    settings = Settings(
        APP_ENV="production",
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        CORS_ALLOWED_ORIGINS="https://rehab.example.edu",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        allowed_res = client.get(
            "/api/v1/health",
            headers={"Origin": "https://rehab.example.edu"},
        )
        assert allowed_res.headers.get("access-control-allow-origin") == "https://rehab.example.edu"

        localhost_res = client.get(
            "/api/v1/health",
            headers={"Origin": "http://localhost:5173"},
        )
        assert localhost_res.headers.get("access-control-allow-origin") is None


def test_wildcard_cors_rejected_by_settings() -> None:
    with pytest.raises(ValueError, match="Wildcard"):
        Settings(APP_ENV="production", CORS_ALLOWED_ORIGINS="*")


def test_health_reports_degraded_when_database_unavailable() -> None:
    settings = Settings(
        APP_ENV="development",
        DATABASE_URL="sqlite:///./nonexistent_dir_xyz/missing.db",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["database"]["status"] == "unavailable"


def test_alembic_upgrade_head_with_database_url_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "alembic_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")

    api_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(api_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(api_dir / "alembic"))
    command.upgrade(alembic_cfg, "head")

    assert db_file.exists()
