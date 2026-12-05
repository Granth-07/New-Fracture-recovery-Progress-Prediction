from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models.case import ScanAnalysis, XrayScan
from app.services.inference_subprocess import (
    InferenceSubprocessError,
    InferenceTimeoutError,
    run_subprocess_inference,
    settings_to_subprocess_dict,
)
from app.services.job_lease import (
    atomic_claim_queued_job,
    is_lease_expired,
    utc_lease_expiry,
    verify_celery_broker,
)
from app.services.storage import resolve_safe_storage_path
from app.services.xray_inference import load_xray_model_bundle, run_xray_inference

_DEFAULT_RUN_XRAY = run_xray_inference
SUBPROCESS_MODULE_ARGS: list[str] | None = None
ON_SUBPROCESS_SPAWN: Callable[[int], None] | None = None


class XrayJobQueue:
    """Bounded background executor and Celery dispatcher for persisted X-ray analysis jobs."""

    def __init__(self, max_workers: int = 1) -> None:
        self._max_workers = max_workers
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="xray-job")
        self._lock = threading.Lock()
        self._shutdown = False

    def ensure_active(self) -> None:
        with self._lock:
            if self._shutdown:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers, thread_name_prefix="xray-job"
                )
                self._shutdown = False

    def active_or_queued_count(self, db: Session) -> int:
        count = db.scalar(
            select(func.count(ScanAnalysis.id)).where(
                ScanAnalysis.status.in_(["queued", "running"])
            )
        )
        return int(count or 0)

    def submit_analysis(
        self,
        analysis_id: str,
        session_factory: sessionmaker[Session],
        settings: Settings,
    ) -> None:
        if settings.job_backend == "celery":
            _dispatch_xray_celery_task(analysis_id, session_factory, settings)
            return

        with self._lock:
            if self._shutdown:
                return
            self._executor.submit(_execute_analysis_job, analysis_id, session_factory, settings)

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown = True
            self._executor.shutdown(wait=True, cancel_futures=False)


def _dispatch_xray_celery_task(
    analysis_id: str,
    session_factory: sessionmaker[Session],
    settings: Settings,
) -> None:
    try:
        verify_celery_broker(settings)
        from app.workers.celery_app import build_celery_app

        app = build_celery_app(settings.effective_broker_url, settings.effective_result_backend)
        app.send_task("app.workers.tasks.run_xray_analysis", args=[analysis_id])
    except Exception as exc:
        # Leave job recoverable in 'queued' so periodic reconciliation delivers once broker recovers
        # (or transitions to terminal 'failed' once job_max_queued_age_seconds expires).
        with session_factory() as db:
            db.execute(
                update(ScanAnalysis)
                .where(ScanAnalysis.id == analysis_id, ScanAnalysis.status == "queued")
                .values(
                    error_message=f"Background broker unavailable: {str(exc)[:300]}",
                )
            )
            db.commit()


def recover_stale_xray_jobs(
    db: Session,
    settings: Settings,
    *,
    queue: XrayJobQueue | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> list[str]:
    """Recover X-ray jobs stuck in 'running' past their worker lease expiration."""
    now = datetime.now(UTC)
    running_rows = db.scalars(
        select(ScanAnalysis).where(ScanAnalysis.status == "running")
    ).all()
    requeued_ids: list[str] = []

    for row in running_rows:
        timeout_sec = float(row.timeout_seconds or settings.xray_inference_timeout_seconds)
        if not is_lease_expired(
            row.lease_expires_at,
            row.started_at,
            timeout_sec,
            settings.job_stale_grace_seconds,
            now,
        ):
            continue

        claim_tok = row.worker_claim_token
        match_clause = (
            (ScanAnalysis.worker_claim_token == claim_tok)
            if claim_tok is not None
            else ScanAnalysis.worker_claim_token.is_(None)
        )

        if row.attempt_count < settings.job_max_attempts:
            # Never transition a job to 'queued' unless a dispatcher can deliver it,
            # or periodic reconciliation will re-dispatch on the next sweep.
            res = db.execute(
                update(ScanAnalysis)
                .where(
                    ScanAnalysis.id == row.id,
                    ScanAnalysis.status == "running",
                    match_clause,
                )
                .values(
                    status="queued",
                    worker_claim_token=None,
                    lease_expires_at=None,
                    error_message="Recovered from interrupted worker execution; re-queued.",
                )
            )
            if int(res.rowcount or 0) == 1:
                scan = db.get(XrayScan, row.scan_id)
                if scan is not None:
                    scan.analysis_status = "queued"
                requeued_ids.append(row.id)
        else:
            res = db.execute(
                update(ScanAnalysis)
                .where(
                    ScanAnalysis.id == row.id,
                    ScanAnalysis.status == "running",
                    match_clause,
                )
                .values(
                    status="failed",
                    worker_claim_token=None,
                    lease_expires_at=None,
                    completed_at=now,
                    error_message=(
                        "Worker terminated mid-inference and exceeded maximum bounded attempts."
                    ),
                )
            )
            if int(res.rowcount or 0) == 1:
                scan = db.get(XrayScan, row.scan_id)
                if scan is not None:
                    scan.analysis_status = "failed"

    db.commit()
    if queue is not None and session_factory is not None:
        for job_id in requeued_ids:
            queue.submit_analysis(job_id, session_factory, settings)
    return requeued_ids


def _run_patched_xray_with_timeout(
    image_path: Path, bundle: Any, timeout_sec: float
) -> dict[str, Any]:
    """Run an injected test callable in a daemon thread without blocking on exit if it hangs."""
    done = threading.Event()
    box: dict[str, Any] = {}

    def _target() -> None:
        try:
            box["result"] = run_xray_inference(image_path, bundle)
        except Exception as exc:  # pragma: no cover - captured via box
            box["error"] = exc
        finally:
            done.set()

    t = threading.Thread(target=_target, name="xray-patched-runner", daemon=True)
    t.start()
    if not done.wait(timeout=max(0.02, float(timeout_sec))):
        raise InferenceTimeoutError(f"X-ray inference timed out after {timeout_sec} seconds.")
    if "error" in box:
        raise box["error"]
    res = box["result"]
    return {
        "model_id": res.model_id,
        "model_version": res.model_version,
        "preprocessing_version": res.preprocessing_version,
        "task_name": res.task_name,
        "predicted_label": res.predicted_label,
        "class_scores": res.class_scores,
        "max_score": res.max_score,
        "normalized_entropy": res.normalized_entropy,
        "is_uncertain": res.is_uncertain,
        "uncertainty_reason": res.uncertainty_reason,
        "limitations": res.limitations,
    }


def _execute_analysis_job(
    analysis_id: str,
    session_factory: sessionmaker[Session],
    settings: Settings,
) -> None:
    claim_token = str(uuid.uuid4())
    now = datetime.now(UTC)

    with session_factory() as db:
        analysis = db.get(ScanAnalysis, analysis_id)
        if analysis is None or analysis.status != "queued":
            return

        if analysis.attempt_count >= settings.job_max_attempts:
            db.execute(
                update(ScanAnalysis)
                .where(ScanAnalysis.id == analysis_id, ScanAnalysis.status == "queued")
                .values(
                    status="failed",
                    error_message="X-ray inference exceeded maximum bounded retry attempts.",
                    completed_at=now,
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            scan = db.get(XrayScan, analysis.scan_id)
            if scan is not None:
                scan.analysis_status = "failed"
            db.commit()
            return

        scan = db.get(XrayScan, analysis.scan_id)
        if scan is None:
            db.execute(
                update(ScanAnalysis)
                .where(ScanAnalysis.id == analysis_id, ScanAnalysis.status == "queued")
                .values(
                    status="failed",
                    error_message="Associated scan record no longer exists.",
                    completed_at=now,
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            db.commit()
            return

        bundle, unavailable_reason = load_xray_model_bundle(
            settings,
            load_sessions=(run_xray_inference is not _DEFAULT_RUN_XRAY),
        )
        if bundle is None:
            db.execute(
                update(ScanAnalysis)
                .where(ScanAnalysis.id == analysis_id, ScanAnalysis.status == "queued")
                .values(
                    status="unavailable",
                    error_message=unavailable_reason or "Experimental X-ray model unavailable.",
                    completed_at=now,
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            scan.analysis_status = "unavailable"
            db.commit()
            return

        timeout_sec = float(analysis.timeout_seconds or settings.xray_inference_timeout_seconds)
        lease_expiry = utc_lease_expiry(timeout_sec, settings.job_stale_grace_seconds)
        claimed = atomic_claim_queued_job(
            db,
            ScanAnalysis,
            analysis_id,
            claim_token,
            lease_expiry,
            now,
            settings.job_max_attempts,
        )
        if not claimed:
            return

        scan = db.get(XrayScan, analysis.scan_id)
        if scan is not None:
            scan.analysis_status = "running"
            db.commit()
        scan_rel_path = scan.original_rel_path if scan else ""
        scan_id = analysis.scan_id

    try:
        image_path = resolve_safe_storage_path(settings.storage_root, scan_rel_path)
        if not image_path.is_file():
            raise FileNotFoundError("Stored scan file missing.")

        if run_xray_inference is _DEFAULT_RUN_XRAY:
            result = run_subprocess_inference(
                {
                    "kind": "xray",
                    "image_path": str(image_path),
                    "settings": settings_to_subprocess_dict(settings),
                },
                timeout_sec,
                module_args=SUBPROCESS_MODULE_ARGS,
                on_spawn=ON_SUBPROCESS_SPAWN,
            )
        else:
            bundle, unavailable_reason = load_xray_model_bundle(
            settings,
            load_sessions=(run_xray_inference is not _DEFAULT_RUN_XRAY),
        )
            if bundle is None:
                raise RuntimeError(unavailable_reason or "Experimental X-ray model unavailable.")
            result = _run_patched_xray_with_timeout(image_path, bundle, timeout_sec)

        completed_at = datetime.now(UTC)
        with session_factory() as db:
            res = db.execute(
                update(ScanAnalysis)
                .where(
                    ScanAnalysis.id == analysis_id,
                    ScanAnalysis.status == "running",
                    ScanAnalysis.worker_claim_token == claim_token,
                )
                .values(
                    status="completed",
                    model_id=result["model_id"],
                    model_version=result["model_version"],
                    preprocessing_version=result["preprocessing_version"],
                    task_name=result["task_name"],
                    localization_status="unavailable",
                    predicted_label=result["predicted_label"],
                    class_scores_json=json.dumps(result["class_scores"]),
                    max_score=result["max_score"],
                    normalized_entropy=result["normalized_entropy"],
                    is_uncertain=result["is_uncertain"],
                    uncertainty_reason=result["uncertainty_reason"],
                    limitations_json=json.dumps(result["limitations"]),
                    error_message=None,
                    completed_at=completed_at,
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            if int(res.rowcount or 0) == 1:
                scan = db.get(XrayScan, scan_id)
                if scan is not None:
                    scan.analysis_status = "completed"
            db.commit()
    except InferenceTimeoutError:
        with session_factory() as db:
            res = db.execute(
                update(ScanAnalysis)
                .where(
                    ScanAnalysis.id == analysis_id,
                    ScanAnalysis.status == "running",
                    ScanAnalysis.worker_claim_token == claim_token,
                )
                .values(
                    status="failed",
                    error_message=f"X-ray inference timed out after {timeout_sec} seconds.",
                    completed_at=datetime.now(UTC),
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            if int(res.rowcount or 0) == 1:
                scan = db.get(XrayScan, scan_id)
                if scan is not None:
                    scan.analysis_status = "failed"
            db.commit()
    except (InferenceSubprocessError, Exception):
        with session_factory() as db:
            res = db.execute(
                update(ScanAnalysis)
                .where(
                    ScanAnalysis.id == analysis_id,
                    ScanAnalysis.status == "running",
                    ScanAnalysis.worker_claim_token == claim_token,
                )
                .values(
                    status="failed",
                    error_message="X-ray inference failed during image processing.",
                    completed_at=datetime.now(UTC),
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            if int(res.rowcount or 0) == 1:
                scan = db.get(XrayScan, scan_id)
                if scan is not None:
                    scan.analysis_status = "failed"
            db.commit()
