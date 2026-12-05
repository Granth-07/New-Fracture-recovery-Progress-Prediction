from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import ensure_utc


def utc_lease_expiry(timeout_seconds: float, grace_seconds: float) -> datetime:
    ttl = max(0.05, float(timeout_seconds) + float(grace_seconds))
    return datetime.now(UTC) + timedelta(seconds=ttl)


def is_lease_expired(
    lease_expires_at: datetime | None,
    started_at: datetime | None,
    timeout_seconds: float,
    grace_seconds: float,
    now: datetime,
) -> bool:
    if lease_expires_at is not None:
        return ensure_utc(lease_expires_at) <= now
    if started_at is not None:
        fallback_deadline = ensure_utc(started_at) + timedelta(
            seconds=max(0.05, float(timeout_seconds) + float(grace_seconds))
        )
        return fallback_deadline <= now
    return False


def atomic_claim_queued_job(
    db: Session,
    model_cls: type[Any],
    job_id: str,
    claim_token: str,
    lease_expires_at: datetime,
    now: datetime,
    max_attempts: int,
    extra_values: dict[str, Any] | None = None,
) -> bool:
    """Atomically transition one queued job into running with a worker lease token."""
    values: dict[str, Any] = {
        "status": "running",
        "worker_claim_token": claim_token,
        "attempt_count": model_cls.attempt_count + 1,
        "started_at": func.coalesce(model_cls.started_at, now),
        "lease_expires_at": lease_expires_at,
    }
    if extra_values:
        values.update(extra_values)

    result = db.execute(
        update(model_cls)
        .where(
            model_cls.id == job_id,
            model_cls.status == "queued",
            model_cls.attempt_count < max_attempts,
        )
        .values(**values)
    )
    db.commit()
    return int(result.rowcount or 0) == 1


def verify_celery_broker(settings: Settings) -> None:
    import redis

    client = redis.Redis.from_url(settings.effective_broker_url, socket_connect_timeout=1.5)
    try:
        client.ping()
    finally:
        client.close()
