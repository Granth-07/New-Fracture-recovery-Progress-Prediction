from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import ensure_utc
from app.models.case import AuditEvent, ClinicianAnnotation, ScanAnalysis, WristCase, XrayScan
from app.models.plan import (
    ExercisePlan,
    PlanExercise,
    PrescriptionRevision,
    RehabilitationPrescription,
)
from app.models.session import ExerciseSession
from app.models.user import User, UserSession
from app.services.storage import ScanStorageError, resolve_safe_storage_path


@dataclass(frozen=True)
class DeletionSummary:
    deleted_cases: int = 0
    deleted_scans: int = 0
    deleted_sessions: int = 0
    removed_files: int = 0


def _unlink_rel_paths(rel_paths: list[str], settings: Settings) -> int:
    removed = 0
    seen: set[str] = set()
    for rel in rel_paths:
        if not rel or rel in seen:
            continue
        seen.add(rel)
        try:
            target = resolve_safe_storage_path(settings.storage_root, rel)
        except ScanStorageError:
            continue
        if target.is_file():
            target.unlink(missing_ok=True)
            removed += 1
    return removed


def delete_scan_with_files(
    db: Session,
    scan: XrayScan,
    actor: User | None,
    settings: Settings,
) -> DeletionSummary:
    """Delete one X-ray scan, dependent analyses/annotations, and private storage files."""
    rel_paths = [scan.original_rel_path, scan.derivative_rel_path]
    scan_id = scan.id
    db.execute(delete(ScanAnalysis).where(ScanAnalysis.scan_id == scan_id))
    db.execute(delete(ClinicianAnnotation).where(ClinicianAnnotation.scan_id == scan_id))
    db.delete(scan)
    db.add(
        AuditEvent(
            actor_user_id=actor.id if actor else None,
            action="scan.delete",
            resource_type="xray_scan",
            resource_id=scan_id,
        )
    )
    db.commit()
    removed = _unlink_rel_paths(rel_paths, settings)
    return DeletionSummary(deleted_scans=1, removed_files=removed)


def delete_session_with_files(
    db: Session,
    session: ExerciseSession,
    actor: User | None,
    settings: Settings,
) -> DeletionSummary:
    """Delete one exercise session, child predictions/jobs/flags/reps, and stored landmarks."""
    rel_paths = [session.sequence_rel_path] if session.sequence_rel_path else []
    session_id = session.id
    db.delete(session)
    db.add(
        AuditEvent(
            actor_user_id=actor.id if actor else None,
            action="session.delete",
            resource_type="exercise_session",
            resource_id=session_id,
        )
    )
    db.commit()
    removed = _unlink_rel_paths(rel_paths, settings)
    return DeletionSummary(deleted_sessions=1, removed_files=removed)


def delete_case_with_files(
    db: Session,
    case: WristCase,
    actor: User | None,
    settings: Settings,
) -> DeletionSummary:
    """Delete an entire wrist case, plans, scans, sessions, and all private files."""
    case_id = case.id
    scans = db.scalars(select(XrayScan).where(XrayScan.case_id == case_id)).all()
    prescriptions = db.scalars(
        select(RehabilitationPrescription).where(RehabilitationPrescription.case_id == case_id)
    ).all()
    sessions = db.scalars(select(ExerciseSession).where(ExerciseSession.case_id == case_id)).all()

    rel_paths: list[str] = []
    for scan in scans:
        rel_paths.extend([scan.original_rel_path, scan.derivative_rel_path])
    for rx in prescriptions:
        if rx.document_rel_path:
            rel_paths.append(rx.document_rel_path)
    for sess in sessions:
        if sess.sequence_rel_path:
            rel_paths.append(sess.sequence_rel_path)

    scan_count = len(scans)
    session_count = len(sessions)

    # Delete sessions BEFORE plans because exercise_sessions.plan_id uses ON DELETE RESTRICT.
    for sess in sessions:
        db.delete(sess)
    db.flush()

    plan_ids = list(
        db.scalars(select(ExercisePlan.id).where(ExercisePlan.case_id == case_id)).all()
    )
    if plan_ids:
        db.execute(delete(PlanExercise).where(PlanExercise.plan_id.in_(plan_ids)))
        db.execute(delete(ExercisePlan).where(ExercisePlan.id.in_(plan_ids)))
        db.flush()
    rx_ids = [rx.id for rx in prescriptions]
    if rx_ids:
        db.execute(
            delete(PrescriptionRevision).where(PrescriptionRevision.prescription_id.in_(rx_ids))
        )
        db.flush()
    db.execute(
        delete(RehabilitationPrescription).where(RehabilitationPrescription.case_id == case_id)
    )
    db.flush()

    db.delete(case)
    db.add(
        AuditEvent(
            actor_user_id=actor.id if actor else None,
            action="case.delete",
            resource_type="wrist_case",
            resource_id=case_id,
        )
    )
    db.commit()
    removed = _unlink_rel_paths(rel_paths, settings)
    return DeletionSummary(
        deleted_cases=1,
        deleted_scans=scan_count,
        deleted_sessions=session_count,
        removed_files=removed,
    )


def cleanup_expired_demo_workspaces(
    db: Session,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> int:
    """Delete expired temporary demo accounts along with their cases and private files."""
    current = now or datetime.now(UTC)
    demo_users = db.scalars(
        select(User).where(
            User.is_demo_account.is_(True),
            User.demo_expires_at.is_not(None),
        )
    ).all()
    removed_users = 0
    for demo_user in demo_users:
        if demo_user.demo_expires_at is None or ensure_utc(demo_user.demo_expires_at) > current:
            continue
        cases = db.scalars(select(WristCase).where(WristCase.patient_id == demo_user.id)).all()
        for case in cases:
            delete_case_with_files(db, case, None, settings)
        db.execute(
            update(AuditEvent)
            .where(AuditEvent.actor_user_id == demo_user.id)
            .values(actor_user_id=None)
        )
        db.execute(delete(UserSession).where(UserSession.user_id == demo_user.id))
        db.delete(demo_user)
        db.commit()
        removed_users += 1
    return removed_users
