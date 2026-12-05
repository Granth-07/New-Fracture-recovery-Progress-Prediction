from __future__ import annotations

import threading

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_process_shutdown, worker_ready, worker_shutdown
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import build_engine, build_session_factory
from app.services.job_reconciler import JobReconciler
from app.services.movement_jobs import (
    MovementJobQueue,
    _execute_movement_job,
    recover_stale_movement_jobs,
)
from app.services.xray_jobs import XrayJobQueue, _execute_analysis_job, recover_stale_xray_jobs
from app.workers.celery_app import celery_app

_WORKER_LOCK = threading.Lock()
_WORKER_ENGINE: Engine | None = None
_WORKER_SESSION_FACTORY: sessionmaker[Session] | None = None
_WORKER_RECONCILER: JobReconciler | None = None
_WORKER_XRAY_QUEUE: XrayJobQueue | None = None
_WORKER_MOVEMENT_QUEUE: MovementJobQueue | None = None


def _get_worker_runtime() -> tuple[sessionmaker[Session], Settings]:
    global _WORKER_ENGINE, _WORKER_SESSION_FACTORY
    settings = get_settings()
    with _WORKER_LOCK:
        if _WORKER_ENGINE is None or _WORKER_SESSION_FACTORY is None:
            _WORKER_ENGINE = build_engine(settings.database_url)
            _WORKER_SESSION_FACTORY = build_session_factory(_WORKER_ENGINE)
        return _WORKER_SESSION_FACTORY, settings


@worker_ready.connect
def _start_worker_reconciler(**_kwargs) -> None:
    global _WORKER_RECONCILER, _WORKER_XRAY_QUEUE, _WORKER_MOVEMENT_QUEUE
    session_factory, settings = _get_worker_runtime()
    with _WORKER_LOCK:
        if _WORKER_RECONCILER is None:
            _WORKER_XRAY_QUEUE = XrayJobQueue(max_workers=1)
            _WORKER_MOVEMENT_QUEUE = MovementJobQueue(max_workers=1)
            _WORKER_RECONCILER = JobReconciler(
                session_factory,
                settings,
                _WORKER_XRAY_QUEUE,
                _WORKER_MOVEMENT_QUEUE,
            )
            _WORKER_RECONCILER.start()


@worker_shutdown.connect
def _stop_worker_reconciler(**_kwargs) -> None:
    global _WORKER_RECONCILER, _WORKER_XRAY_QUEUE, _WORKER_MOVEMENT_QUEUE
    with _WORKER_LOCK:
        reconciler = _WORKER_RECONCILER
        xq = _WORKER_XRAY_QUEUE
        mq = _WORKER_MOVEMENT_QUEUE
        _WORKER_RECONCILER = None
        _WORKER_XRAY_QUEUE = None
        _WORKER_MOVEMENT_QUEUE = None
    if reconciler is not None:
        reconciler.stop()
    if xq is not None:
        xq.shutdown()
    if mq is not None:
        mq.shutdown()


@worker_process_shutdown.connect
def _dispose_worker_engine(**_kwargs) -> None:
    global _WORKER_ENGINE, _WORKER_SESSION_FACTORY
    with _WORKER_LOCK:
        if _WORKER_ENGINE is not None:
            _WORKER_ENGINE.dispose()
        _WORKER_ENGINE = None
        _WORKER_SESSION_FACTORY = None


@celery_app.task(
    name="app.workers.tasks.run_xray_analysis",
    bind=True,
    max_retries=1,
    soft_time_limit=60,
    time_limit=75,
)
def run_xray_analysis_task(self, analysis_id: str) -> str:
    """Execute one persisted X-ray classification job in Celery worker."""
    session_factory, settings = _get_worker_runtime()
    try:
        _execute_analysis_job(analysis_id, session_factory, settings)
    except SoftTimeLimitExceeded:
        with session_factory() as db:
            recover_stale_xray_jobs(db, settings)
    return analysis_id


@celery_app.task(
    name="app.workers.tasks.run_movement_inference",
    bind=True,
    max_retries=1,
    soft_time_limit=60,
    time_limit=75,
)
def run_movement_inference_task(self, job_id: str) -> str:
    """Execute one persisted ONNX movement sequence inference job in Celery worker."""
    session_factory, settings = _get_worker_runtime()
    try:
        _execute_movement_job(job_id, session_factory, settings)
    except SoftTimeLimitExceeded:
        with session_factory() as db:
            recover_stale_movement_jobs(db, settings)
    return job_id
