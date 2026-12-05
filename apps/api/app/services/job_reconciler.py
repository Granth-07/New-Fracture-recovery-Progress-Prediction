from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.security import ensure_utc
from app.models.case import ScanAnalysis, XrayScan
from app.models.session import ExerciseSession, MovementInferenceJob
from app.services.movement_jobs import MovementJobQueue, recover_stale_movement_jobs
from app.services.xray_jobs import XrayJobQueue, recover_stale_xray_jobs

logger = logging.getLogger(__name__)


def reconcile_pending_jobs(
    session_factory: sessionmaker,
    settings: Settings,
    xray_queue: XrayJobQueue,
    movement_queue: MovementJobQueue,
    *,
    dispatch_tracker: dict[tuple[str, str], float] | None = None,
) -> dict[str, int]:
    """Recover stale running jobs and re-dispatch or expire stranded queued jobs."""
    now = datetime.now(UTC)
    monotonic_now = time.monotonic()
    grace_sec = float(settings.job_reconcile_queued_grace_seconds)
    max_age_sec = float(settings.job_max_queued_age_seconds)

    with session_factory() as db:
        xray_requeued = recover_stale_xray_jobs(
            db, settings, queue=xray_queue, session_factory=session_factory
        )
        movement_requeued = recover_stale_movement_jobs(
            db, settings, queue=movement_queue, session_factory=session_factory
        )

        # Avoid double-dispatching jobs just handled by stale-running recovery on this tick.
        if dispatch_tracker is not None:
            for jid in xray_requeued:
                dispatch_tracker[("xray", jid)] = monotonic_now
            for jid in movement_requeued:
                dispatch_tracker[("movement", jid)] = monotonic_now

        xray_dispatch_ids: list[str] = []
        movement_dispatch_ids: list[str] = []
        expired_count = 0

        xray_queued = db.scalars(
            select(ScanAnalysis).where(ScanAnalysis.status == "queued")
        ).all()
        for row in xray_queued:
            age_sec = (now - ensure_utc(row.created_at)).total_seconds()
            if row.attempt_count >= settings.job_max_attempts or age_sec >= max_age_sec:
                msg = (
                    row.error_message
                    or "Queued X-ray analysis job exceeded maximum delivery age/attempts."
                )
                if "exceeded" not in msg.lower():
                    msg = f"{msg} (exceeded maximum {max_age_sec:.1f}s delivery window)"
                res = db.execute(
                    update(ScanAnalysis)
                    .where(ScanAnalysis.id == row.id, ScanAnalysis.status == "queued")
                    .values(
                        status="failed",
                        error_message=msg[:500],
                        completed_at=now,
                        worker_claim_token=None,
                        lease_expires_at=None,
                    )
                )
                if int(res.rowcount or 0) == 1:
                    scan = db.get(XrayScan, row.scan_id)
                    if scan is not None:
                        scan.analysis_status = "failed"
                    expired_count += 1
                continue

            if age_sec < grace_sec:
                continue
            last_sent = (
                dispatch_tracker.get(("xray", row.id)) if dispatch_tracker is not None else None
            )
            if last_sent is not None and (monotonic_now - last_sent) < grace_sec:
                continue
            xray_dispatch_ids.append(row.id)
            if dispatch_tracker is not None:
                dispatch_tracker[("xray", row.id)] = monotonic_now

        mov_queued = db.scalars(
            select(MovementInferenceJob).where(MovementInferenceJob.status == "queued")
        ).all()
        for row in mov_queued:
            age_sec = (now - ensure_utc(row.created_at)).total_seconds()
            if row.attempt_count >= settings.job_max_attempts or age_sec >= max_age_sec:
                msg = (
                    row.error_message
                    or "Queued movement inference job exceeded maximum delivery age/attempts."
                )
                if "exceeded" not in msg.lower():
                    msg = f"{msg} (exceeded maximum {max_age_sec:.1f}s delivery window)"
                res = db.execute(
                    update(MovementInferenceJob)
                    .where(
                        MovementInferenceJob.id == row.id,
                        MovementInferenceJob.status == "queued",
                    )
                    .values(
                        status="failed",
                        error_message=msg[:500],
                        completed_at=now,
                        worker_claim_token=None,
                        lease_expires_at=None,
                    )
                )
                if int(res.rowcount or 0) == 1:
                    sess = db.get(ExerciseSession, row.session_id)
                    if sess is not None:
                        sess.movement_model_status = "failed"
                    expired_count += 1
                continue

            if age_sec < grace_sec:
                continue
            last_sent = (
                dispatch_tracker.get(("movement", row.id))
                if dispatch_tracker is not None
                else None
            )
            if last_sent is not None and (monotonic_now - last_sent) < grace_sec:
                continue
            movement_dispatch_ids.append(row.id)
            if dispatch_tracker is not None:
                dispatch_tracker[("movement", row.id)] = monotonic_now

        if expired_count:
            db.commit()

    # Keep dispatch_tracker bounded
    if dispatch_tracker is not None and len(dispatch_tracker) > 1024:
        cutoff = monotonic_now - max(grace_sec * 4.0, 60.0)
        stale_keys = [k for k, ts in dispatch_tracker.items() if ts < cutoff]
        for k in stale_keys:
            dispatch_tracker.pop(k, None)

    for jid in xray_dispatch_ids:
        xray_queue.submit_analysis(jid, session_factory, settings)
    for jid in movement_dispatch_ids:
        movement_queue.submit_inference(jid, session_factory, settings)

    return {
        "xray_requeued": len(xray_requeued),
        "movement_requeued": len(movement_requeued),
        "xray_dispatched": len(xray_dispatch_ids),
        "movement_dispatched": len(movement_dispatch_ids),
        "expired": expired_count,
    }


class JobReconciler:
    """Periodic background reconciler recovering stale or stranded jobs without API polling."""

    def __init__(
        self,
        session_factory: sessionmaker,
        settings: Settings,
        xray_queue: XrayJobQueue,
        movement_queue: MovementJobQueue,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._xray_queue = xray_queue
        self._movement_queue = movement_queue
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._dispatch_tracker: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop, name="job-reconciler", daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            thread = self._thread
            self._stop_event.set()
        if thread is not None and thread.is_alive():
            thread.join(timeout=3.0)
        with self._lock:
            self._thread = None

    def run_once(self) -> dict[str, int]:
        return reconcile_pending_jobs(
            self._session_factory,
            self._settings,
            self._xray_queue,
            self._movement_queue,
            dispatch_tracker=self._dispatch_tracker,
        )

    def _run_loop(self) -> None:
        interval = max(0.05, float(self._settings.job_reconcile_interval_seconds))
        while not self._stop_event.wait(interval):
            try:
                self.run_once()
            except Exception as exc:  # pragma: no cover - defensive loop guard
                logger.warning("Periodic job reconciliation pass failed: %s", exc)
