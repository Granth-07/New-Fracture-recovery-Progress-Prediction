from datetime import UTC, datetime

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

from app.core.db import check_database_status
from app.schemas.health import (
    CapabilityStatus,
    DatabaseHealth,
    DependencyChecks,
    HealthResponse,
    ReadyResponse,
)
from app.services.movement_inference import check_movement_model_availability
from app.services.xray_inference import check_xray_model_availability

router = APIRouter()


def _check_storage_writable(settings) -> str:
    try:
        root = settings.storage_root
        root.mkdir(parents=True, exist_ok=True)
        probe = root / ".ready_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return "writable"
    except OSError:
        return "unavailable"


def _check_broker_status(settings) -> str:
    if settings.job_backend != "celery":
        return "not_configured"
    try:
        import redis

        client = redis.Redis.from_url(settings.effective_broker_url, socket_connect_timeout=1.5)
        try:
            return "connected" if bool(client.ping()) else "unavailable"
        finally:
            client.close()
    except Exception:
        return "unavailable"


@router.get("/health", response_model=HealthResponse, summary="API and database health status")
def get_health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    engine = request.app.state.db_engine
    db_status, db_dialect = check_database_status(engine, settings)
    xray_status, _ = check_xray_model_availability(settings)
    movement_status, _ = check_movement_model_availability(settings)

    overall_status = "ok" if db_status == "connected" else "degraded"
    return HealthResponse(
        status=overall_status,
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp_utc=datetime.now(UTC),
        database=DatabaseHealth(status=db_status, dialect=db_dialect),
        capabilities=CapabilityStatus(
            xray_analysis="available" if xray_status == "available" else "unavailable",
            movement_analysis="available" if movement_status == "available" else "unavailable",
            outcome_forecasting="unavailable",
        ),
        notice="Research prototype only; clinical validation is not established.",
    )


@router.get("/ready", response_model=ReadyResponse, summary="Dependency readiness status")
def get_readiness(request: Request):
    settings = request.app.state.settings
    engine = request.app.state.db_engine
    db_status, _ = check_database_status(engine, settings)
    storage_status = _check_storage_writable(settings)
    broker_status = _check_broker_status(settings)
    xray_status, _ = check_xray_model_availability(settings)
    movement_status, _ = check_movement_model_availability(settings)

    broker_ok = broker_status in {"connected", "not_configured"}
    is_ready = db_status == "connected" and storage_status == "writable" and broker_ok

    payload = ReadyResponse(
        status="ready" if is_ready else "not_ready",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        job_backend=settings.job_backend,
        timestamp_utc=datetime.now(UTC),
        checks=DependencyChecks(
            database="connected" if db_status == "connected" else "unavailable",
            storage="writable" if storage_status == "writable" else "unavailable",
            broker=broker_status,  # type: ignore[arg-type]
        ),
        capabilities=CapabilityStatus(
            xray_analysis="available" if xray_status == "available" else "unavailable",
            movement_analysis="available" if movement_status == "available" else "unavailable",
            outcome_forecasting="unavailable",
        ),
        notice="Research prototype only; clinical validation is not established.",
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload.model_dump(mode="json"),
    )
