from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_LOCALHOST_ORIGIN_REGEX = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Wrist Fracture Rehabilitation Research API"
    app_version: str = "0.1.0"
    app_env: Literal["development", "production"] = Field(
        default="development",
        validation_alias="APP_ENV",
    )
    api_v1_prefix: str = "/api/v1"
    api_host: str = Field(default="127.0.0.1", validation_alias="API_HOST")
    api_port: int = Field(default=8000, validation_alias="API_PORT")
    database_url: str = Field(
        default="sqlite:///./fracture_rehab.db",
        validation_alias="DATABASE_URL",
    )
    cors_allowed_origins: str = Field(
        default="",
        validation_alias="CORS_ALLOWED_ORIGINS",
    )

    session_cookie_name: str = "rehab_session"
    csrf_cookie_name: str = "rehab_csrf"
    session_ttl_hours: int = Field(default=24, ge=1, le=720, validation_alias="SESSION_TTL_HOURS")
    login_max_attempts: int = Field(default=5, ge=1, le=100, validation_alias="LOGIN_MAX_ATTEMPTS")
    login_window_seconds: int = Field(
        default=60, ge=5, le=3600, validation_alias="LOGIN_WINDOW_SECONDS"
    )

    private_storage_dir: str = Field(
        default="./private_storage",
        validation_alias="PRIVATE_STORAGE_DIR",
    )
    max_scan_upload_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=1024,
        le=50 * 1024 * 1024,
        validation_alias="MAX_SCAN_UPLOAD_BYTES",
    )
    min_scan_dimension_px: int = 64
    max_scan_dimension_px: int = 8192
    max_scan_pixels: int = 40_000_000
    display_derivative_max_px: int = 2048

    xray_model_enabled: bool = Field(default=True, validation_alias="XRAY_MODEL_ENABLED")
    xray_model_manifest_path: str = Field(
        default="../../ml/artifacts/xray_classifier/manifest.json",
        validation_alias="XRAY_MODEL_MANIFEST_PATH",
    )
    xray_max_queued_jobs: int = Field(default=16, ge=1, le=128)
    xray_inference_timeout_seconds: float = Field(
        default=15.0,
        ge=0.05,
        le=120.0,
        validation_alias="XRAY_INFERENCE_TIMEOUT_SECONDS",
    )

    movement_model_enabled: bool = Field(default=True, validation_alias="MOVEMENT_MODEL_ENABLED")
    movement_model_registry_path: str = Field(
        default="../../ml/artifacts/movement_models/registry.json",
        validation_alias="MOVEMENT_MODEL_REGISTRY_PATH",
    )
    movement_reports_dir: str = Field(
        default="../../ml/reports",
        validation_alias="MOVEMENT_REPORTS_DIR",
    )
    movement_max_queued_jobs: int = Field(default=16, ge=1, le=128)
    movement_inference_timeout_seconds: float = Field(
        default=15.0,
        ge=0.05,
        le=120.0,
        validation_alias="MOVEMENT_INFERENCE_TIMEOUT_SECONDS",
    )

    job_stale_grace_seconds: float = Field(
        default=5.0,
        ge=0.0,
        le=300.0,
        validation_alias="JOB_STALE_GRACE_SECONDS",
    )
    job_max_attempts: int = Field(
        default=2,
        ge=1,
        le=10,
        validation_alias="JOB_MAX_ATTEMPTS",
    )
    job_reconcile_interval_seconds: float = Field(
        default=5.0,
        ge=0.05,
        le=300.0,
        validation_alias="JOB_RECONCILE_INTERVAL_SECONDS",
    )
    job_reconcile_queued_grace_seconds: float = Field(
        default=2.0,
        ge=0.02,
        le=300.0,
        validation_alias="JOB_RECONCILE_QUEUED_GRACE_SECONDS",
    )
    job_max_queued_age_seconds: float = Field(
        default=300.0,
        ge=0.1,
        le=86400.0,
        validation_alias="JOB_MAX_QUEUED_AGE_SECONDS",
    )

    job_backend: Literal["local", "celery"] = Field(default="local", validation_alias="JOB_BACKEND")
    redis_url: str = Field(default="redis://127.0.0.1:6379/0", validation_alias="REDIS_URL")
    celery_broker_url: str | None = Field(default=None, validation_alias="CELERY_BROKER_URL")
    celery_result_backend: str | None = Field(
        default=None, validation_alias="CELERY_RESULT_BACKEND"
    )
    cookie_secure: bool | None = Field(default=None, validation_alias="COOKIE_SECURE")
    retention_session_days: int = Field(
        default=30, ge=1, le=3650, validation_alias="RETENTION_SESSION_DAYS"
    )

    @field_validator("cors_allowed_origins")
    @classmethod
    def validate_cors_origins(cls, value: str) -> str:
        origins = [item.strip() for item in value.split(",") if item.strip()]
        if "*" in origins:
            raise ValueError("Wildcard '*' is not permitted in CORS_ALLOWED_ORIGINS.")
        return ",".join(origins)

    @property
    def production_cors_origins(self) -> list[str]:
        if not self.cors_allowed_origins:
            return []
        return [
            origin.strip().rstrip("/")
            for origin in self.cors_allowed_origins.split(",")
            if origin.strip()
        ]

    @property
    def storage_root(self) -> Path:
        return Path(self.private_storage_dir).resolve()

    @property
    def effective_broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def effective_result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url

    @property
    def cookies_secure(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
