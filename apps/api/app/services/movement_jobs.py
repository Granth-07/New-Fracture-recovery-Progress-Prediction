from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models.session import ExerciseSession, MovementInferenceJob, MovementModelPrediction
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
from app.services.movement_inference import (
    MovementSequenceError,
    load_movement_registry,
    run_movement_registry_inference,
)
from app.services.storage import resolve_safe_storage_path

_DEFAULT_RUN_MOVEMENT = run_movement_registry_inference
SUBPROCESS_MODULE_ARGS: list[str] | None = None
ON_SUBPROCESS_SPAWN: Callable[[int], None] | None = None


class MovementJobQueue:
    """Bounded worker pool and Celery dispatcher for ONNX movement sequence inference."""

    def __init__(self, max_workers: int = 1) -> None:
        self._max_workers = max_workers
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="movement-job"
        )
        self._lock = threading.Lock()
        self._shutdown = False

    def ensure_active(self) -> None:
        with self._lock:
            if self._shutdown:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers, thread_name_prefix="movement-job"
                )
                self._shutdown = False

    def active_or_queued_count(self, db: Session) -> int:
        count = db.scalar(
            select(func.count(MovementInferenceJob.id)).where(
                MovementInferenceJob.status.in_(["queued", "running"])
            )
        )
        return int(count or 0)

    def submit_inference(
        self,
        job_id: str,
        session_factory: sessionmaker[Session],
        settings: Settings,
    ) -> None:
        if settings.job_backend == "celery":
            _dispatch_movement_celery_task(job_id, session_factory, settings)
            return

        with self._lock:
            if self._shutdown:
                return
            self._executor.submit(_execute_movement_job, job_id, session_factory, settings)

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown = True
            self._executor.shutdown(wait=True, cancel_futures=False)


def _dispatch_movement_celery_task(
    job_id: str,
    session_factory: sessionmaker[Session],
    settings: Settings,
) -> None:
    try:
        verify_celery_broker(settings)
        from app.workers.celery_app import build_celery_app

        app = build_celery_app(settings.effective_broker_url, settings.effective_result_backend)
        app.send_task("app.workers.tasks.run_movement_inference", args=[job_id])
    except Exception as exc:
        # Leave job recoverable in 'queued' so periodic reconciliation delivers once broker recovers
        # (or transitions to terminal 'failed' once job_max_queued_age_seconds expires).
        with session_factory() as db:
            db.execute(
                update(MovementInferenceJob)
                .where(
                    MovementInferenceJob.id == job_id,
                    MovementInferenceJob.status == "queued",
                )
                .values(
                    error_message=f"Background broker unavailable: {str(exc)[:300]}",
                )
            )
            db.commit()


def recover_stale_movement_jobs(
    db: Session,
    settings: Settings,
    *,
    queue: MovementJobQueue | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> list[str]:
    """Recover movement jobs stuck in 'running' past their worker lease expiration."""
    now = datetime.now(UTC)
    running_rows = db.scalars(
        select(MovementInferenceJob).where(MovementInferenceJob.status == "running")
    ).all()
    requeued_ids: list[str] = []

    for row in running_rows:
        timeout_sec = float(row.timeout_seconds or settings.movement_inference_timeout_seconds)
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
            (MovementInferenceJob.worker_claim_token == claim_tok)
            if claim_tok is not None
            else MovementInferenceJob.worker_claim_token.is_(None)
        )

        if row.attempt_count < settings.job_max_attempts:
            res = db.execute(
                update(MovementInferenceJob)
                .where(
                    MovementInferenceJob.id == row.id,
                    MovementInferenceJob.status == "running",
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
                sess = db.get(ExerciseSession, row.session_id)
                if sess is not None:
                    sess.movement_model_status = "queued"
                requeued_ids.append(row.id)
        else:
            res = db.execute(
                update(MovementInferenceJob)
                .where(
                    MovementInferenceJob.id == row.id,
                    MovementInferenceJob.status == "running",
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
                sess = db.get(ExerciseSession, row.session_id)
                if sess is not None:
                    sess.movement_model_status = "failed"

    db.commit()
    if queue is not None and session_factory is not None:
        for job_id in requeued_ids:
            queue.submit_inference(job_id, session_factory, settings)
    return requeued_ids


def _run_patched_movement_with_timeout(
    artifact: dict[str, Any], registry: Any, timeout_sec: float
) -> list[dict[str, Any]]:
    done = threading.Event()
    box: dict[str, Any] = {}

    def _target() -> None:
        try:
            box["outputs"] = run_movement_registry_inference(artifact, registry)
        except Exception as exc:
            box["error"] = exc
        finally:
            done.set()

    t = threading.Thread(target=_target, name="mov-patched-runner", daemon=True)
    t.start()
    if not done.wait(timeout=max(0.02, float(timeout_sec))):
        raise InferenceTimeoutError(f"Movement inference timed out after {timeout_sec} seconds.")
    if "error" in box:
        raise box["error"]
    return [
        {
            "task_name": item.task_name,
            "model_name": item.model_name,
            "model_version": item.model_version,
            "preprocessing_version": item.preprocessing_version,
            "onnx_sha256": item.onnx_sha256,
            "predicted_label": item.predicted_label,
            "class_scores": item.class_scores,
            "max_score": item.max_score,
            "latency_ms": item.latency_ms,
            "limitations": item.limitations,
        }
        for item in box["outputs"]
    ]


def _execute_movement_job(
    job_id: str,
    session_factory: sessionmaker[Session],
    settings: Settings,
) -> None:
    claim_token = str(uuid.uuid4())
    now = datetime.now(UTC)

    with session_factory() as db:
        job = db.get(MovementInferenceJob, job_id)
        if job is None or job.status != "queued":
            return

        if job.attempt_count >= settings.job_max_attempts:
            db.execute(
                update(MovementInferenceJob)
                .where(MovementInferenceJob.id == job_id, MovementInferenceJob.status == "queued")
                .values(
                    status="failed",
                    error_message="Movement inference exceeded maximum bounded retry attempts.",
                    completed_at=now,
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            sess = db.get(ExerciseSession, job.session_id)
            if sess is not None:
                sess.movement_model_status = "failed"
            db.commit()
            return

        sess = db.get(ExerciseSession, job.session_id)
        if sess is None:
            db.execute(
                update(MovementInferenceJob)
                .where(MovementInferenceJob.id == job_id, MovementInferenceJob.status == "queued")
                .values(
                    status="failed",
                    error_message="Associated exercise session record no longer exists.",
                    completed_at=now,
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            db.commit()
            return

        if sess.sequence_rel_path is None:
            db.execute(
                update(MovementInferenceJob)
                .where(MovementInferenceJob.id == job_id, MovementInferenceJob.status == "queued")
                .values(
                    status="failed",
                    error_message="No landmark sequence has been uploaded for this session.",
                    completed_at=now,
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            sess.movement_model_status = "failed"
            db.commit()
            return

        registry, unavailable_reason = load_movement_registry(
            settings,
            load_sessions=(run_movement_registry_inference is not _DEFAULT_RUN_MOVEMENT),
        )
        if registry is None:
            db.execute(
                update(MovementInferenceJob)
                .where(MovementInferenceJob.id == job_id, MovementInferenceJob.status == "queued")
                .values(
                    status="unavailable",
                    error_message=unavailable_reason or "Movement ONNX models are unavailable.",
                    completed_at=now,
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            sess.movement_model_status = "unavailable"
            db.commit()
            return

        timeout_sec = float(job.timeout_seconds or settings.movement_inference_timeout_seconds)
        lease_expiry = utc_lease_expiry(timeout_sec, settings.job_stale_grace_seconds)
        claimed = atomic_claim_queued_job(
            db,
            MovementInferenceJob,
            job_id,
            claim_token,
            lease_expiry,
            now,
            settings.job_max_attempts,
            extra_values={
                "registry_version": registry.registry_version,
                "preprocessing_version": registry.preprocessing_version,
            },
        )
        if not claimed:
            return

        sess = db.get(ExerciseSession, job.session_id)
        if sess is not None:
            sess.movement_model_status = "running"
            db.commit()
        session_id = job.session_id
        seq_rel_path = sess.sequence_rel_path if sess else None
        seq_sha256 = sess.sequence_sha256 if sess else None

    try:
        if not seq_rel_path:
            raise FileNotFoundError("Stored landmark sequence path is missing.")
        seq_path = resolve_safe_storage_path(settings.storage_root, seq_rel_path)
        if not seq_path.is_file():
            raise FileNotFoundError("Stored landmark sequence file is missing.")
        raw_bytes = seq_path.read_bytes()
        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        if seq_sha256 and actual_sha != seq_sha256:
            raise MovementSequenceError("Stored landmark sequence checksum mismatch.")

        if run_movement_registry_inference is _DEFAULT_RUN_MOVEMENT:
            out_payload = run_subprocess_inference(
                {
                    "kind": "movement",
                    "artifact_path": str(seq_path),
                    "settings": settings_to_subprocess_dict(settings),
                },
                timeout_sec,
                module_args=SUBPROCESS_MODULE_ARGS,
                on_spawn=ON_SUBPROCESS_SPAWN,
            )
            predictions = list(out_payload.get("predictions") or [])
        else:
            artifact = json.loads(raw_bytes.decode("utf-8"))
            registry, unavailable_reason = load_movement_registry(
            settings,
            load_sessions=(run_movement_registry_inference is not _DEFAULT_RUN_MOVEMENT),
        )
            if registry is None:
                raise RuntimeError(
                    unavailable_reason or "Movement ONNX models became unavailable."
                )
            predictions = _run_patched_movement_with_timeout(artifact, registry, timeout_sec)

        with session_factory() as db:
            locked_job = db.scalar(
                select(MovementInferenceJob).where(
                    MovementInferenceJob.id == job_id,
                    MovementInferenceJob.status == "running",
                    MovementInferenceJob.worker_claim_token == claim_token,
                )
            )
            sess = db.get(ExerciseSession, session_id)
            if locked_job is None or sess is None:
                return

            existing_keys = set(
                db.execute(
                    select(
                        MovementModelPrediction.task_name, MovementModelPrediction.model_name
                    ).where(MovementModelPrediction.job_id == job_id)
                ).all()
            )
            for item in predictions:
                if (item["task_name"], item["model_name"]) in existing_keys:
                    continue
                db.add(
                    MovementModelPrediction(
                        job_id=locked_job.id,
                        session_id=sess.id,
                        task_name=item["task_name"],
                        model_name=item["model_name"],
                        model_version=item["model_version"],
                        preprocessing_version=item["preprocessing_version"],
                        onnx_sha256=item["onnx_sha256"],
                        status="completed",
                        predicted_label=item["predicted_label"],
                        class_scores_json=json.dumps(item["class_scores"]),
                        max_score=item["max_score"],
                        latency_ms=item["latency_ms"],
                        limitations_json=json.dumps(item["limitations"]),
                    )
                )

            res = db.execute(
                update(MovementInferenceJob)
                .where(
                    MovementInferenceJob.id == job_id,
                    MovementInferenceJob.status == "running",
                    MovementInferenceJob.worker_claim_token == claim_token,
                )
                .values(
                    status="completed",
                    error_message=None,
                    completed_at=datetime.now(UTC),
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            if int(res.rowcount or 0) == 1:
                sess.movement_model_status = "completed"
                db.commit()
            else:
                db.rollback()

    except InferenceTimeoutError:
        with session_factory() as db:
            res = db.execute(
                update(MovementInferenceJob)
                .where(
                    MovementInferenceJob.id == job_id,
                    MovementInferenceJob.status == "running",
                    MovementInferenceJob.worker_claim_token == claim_token,
                )
                .values(
                    status="failed",
                    error_message=f"Movement inference timed out after {timeout_sec} seconds.",
                    completed_at=datetime.now(UTC),
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            if int(res.rowcount or 0) == 1:
                sess = db.get(ExerciseSession, session_id)
                if sess is not None:
                    sess.movement_model_status = "failed"
            db.commit()
    except (
        MovementSequenceError,
        FileNotFoundError,
        json.JSONDecodeError,
        InferenceSubprocessError,
        Exception,
    ) as exc:
        with session_factory() as db:
            res = db.execute(
                update(MovementInferenceJob)
                .where(
                    MovementInferenceJob.id == job_id,
                    MovementInferenceJob.status == "running",
                    MovementInferenceJob.worker_claim_token == claim_token,
                )
                .values(
                    status="failed",
                    error_message=str(exc)[:500] or "Movement inference worker error.",
                    completed_at=datetime.now(UTC),
                    worker_claim_token=None,
                    lease_expires_at=None,
                )
            )
            if int(res.rowcount or 0) == 1:
                sess = db.get(ExerciseSession, session_id)
                if sess is not None:
                    sess.movement_model_status = "failed"
            db.commit()
