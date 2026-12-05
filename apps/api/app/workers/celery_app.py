from __future__ import annotations

from celery import Celery

from app.core.config import get_settings


def build_celery_app(broker_url: str | None = None, result_backend: str | None = None) -> Celery:
    """Create a Celery application configured from environment settings."""
    settings = get_settings()
    app = Celery(
        "wrist_rehab_worker",
        broker=broker_url or settings.effective_broker_url,
        backend=result_backend or settings.effective_result_backend,
        include=["app.workers.tasks"],
    )
    app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        task_track_started=True,
        broker_connection_retry_on_startup=True,
        broker_transport_options={"socket_connect_timeout": 2, "socket_timeout": 5},
    )
    return app


celery_app = build_celery_app()
