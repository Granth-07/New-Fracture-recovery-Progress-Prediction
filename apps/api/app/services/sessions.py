import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.config import Settings
from app.core.timezone import resolve_schedule_date
from app.models.case import AuditEvent, WristCase
from app.models.plan import Exercise, ExercisePlan, PlanExercise, RehabilitationPrescription
from app.models.session import (
    ClinicianReviewFlag,
    ExerciseSession,
    MovementInferenceJob,
    MovementModelPrediction,
    SessionRepEvent,
)
from app.models.user import User
from app.schemas.session import (
    CaseFunctionalTrendResponse,
    ClinicianFlagResponse,
    ExerciseSessionResponse,
    FlagReviewRequest,
    MovementInferenceJobResponse,
    MovementModelPredictionResponse,
    RepComplianceStatus,
    RepEventResponse,
    SequenceUploadRequest,
    SessionCompleteRequest,
    SessionCreateRequest,
    TrendBaselineSummary,
    TrendMeasurementChange,
)
from app.services.movement_inference import check_movement_model_availability
from app.services.movement_jobs import MovementJobQueue, recover_stale_movement_jobs
from app.services.storage import resolve_safe_storage_path
from app.services.wrist_features import compute_sequence_features

MAX_SEQUENCE_UPLOAD_BYTES = 8 * 1024 * 1024  # 8 MB bounded JSON landmark upload
MEASUREMENT_UNCERTAINTY_DEG = 5.0
BASELINE_REQUIRED_SESSIONS = 3
COMPARABLE_PROTOCOL = "side_on_sagittal_v1"


def load_session_or_404(db: Session, session_id: str) -> ExerciseSession:
    session = db.scalar(
        select(ExerciseSession)
        .options(
            selectinload(ExerciseSession.rep_events),
            selectinload(ExerciseSession.flags),
            selectinload(ExerciseSession.inference_jobs).selectinload(
                MovementInferenceJob.predictions
            ),
            selectinload(ExerciseSession.model_predictions),
        )
        .where(ExerciseSession.id == session_id)
    )
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exercise session not found.",
        )
    return session


def serialize_prediction(pred: MovementModelPrediction) -> MovementModelPredictionResponse:
    scores = json.loads(pred.class_scores_json) if pred.class_scores_json else {}
    limitations = json.loads(pred.limitations_json) if pred.limitations_json else []
    return MovementModelPredictionResponse(
        id=pred.id,
        job_id=pred.job_id,
        task_name=pred.task_name,
        model_name=pred.model_name,
        model_version=pred.model_version,
        preprocessing_version=pred.preprocessing_version,
        onnx_sha256=pred.onnx_sha256,
        status=pred.status,  # type: ignore[arg-type]
        predicted_label=pred.predicted_label,
        class_scores={str(k): float(v) for k, v in scores.items()},
        max_score=pred.max_score,
        latency_ms=pred.latency_ms,
        limitations=[str(x) for x in limitations],
        error_message=pred.error_message,
        created_at=pred.created_at,
    )


def serialize_inference_job(job: MovementInferenceJob) -> MovementInferenceJobResponse:
    preds = [
        serialize_prediction(p)
        for p in sorted(job.predictions, key=lambda x: (x.task_name, x.model_name))
    ]
    return MovementInferenceJobResponse(
        id=job.id,
        session_id=job.session_id,
        status=job.status,  # type: ignore[arg-type]
        registry_version=job.registry_version,
        preprocessing_version=job.preprocessing_version,
        timeout_seconds=job.timeout_seconds,
        error_message=job.error_message,
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
        predictions=preds,
    )


def _classify_rep_rom_status(
    *,
    client_within_rom: bool,
    peak_flexion_deg: float | None,
    peak_extension_deg: float | None,
    plan: ExercisePlan | None,
) -> RepComplianceStatus:
    """Classify a repetition into verified_within_rom, verified_outside_rom, or unverified.

    Missing angle evidence or unrecorded ROM bounds never credit plan compliance and never
    fabricate a 'within doctor's permitted range' claim.
    """
    if plan is not None:
        for deg in (peak_flexion_deg, peak_extension_deg):
            if deg is None:
                continue
            if plan.permitted_rom_max_deg is not None and deg > plan.permitted_rom_max_deg:
                return "verified_outside_rom"
            if plan.permitted_rom_min_deg is not None and deg < plan.permitted_rom_min_deg:
                return "verified_outside_rom"

    if (
        plan is None
        or peak_flexion_deg is None
        or peak_extension_deg is None
        or plan.permitted_rom_min_deg is None
        or plan.permitted_rom_max_deg is None
    ):
        return "unverified"

    if not client_within_rom:
        return "verified_outside_rom"

    return "verified_within_rom"


def _is_rep_within_plan(
    *,
    client_within_rom: bool,
    peak_flexion_deg: float | None,
    peak_extension_deg: float | None,
    plan: ExercisePlan | None,
) -> bool:
    return (
        _classify_rep_rom_status(
            client_within_rom=client_within_rom,
            peak_flexion_deg=peak_flexion_deg,
            peak_extension_deg=peak_extension_deg,
            plan=plan,
        )
        == "verified_within_rom"
    )


def _compute_session_rep_counts(
    session: ExerciseSession,
    plan: ExercisePlan | None,
) -> tuple[int, int, int]:
    """Return (compliant_reps, out_of_range_reps, unverified_reps).

    Invariant:
        compliant_reps + out_of_range_reps + unverified_reps == max(0, session.completed_reps)
    Missing events or missing required peak angles stay unverified and never inflate adherence.
    """
    completed = max(0, session.completed_reps)
    if completed == 0:
        return (0, 0, 0)

    seen_indices: set[int] = set()
    unique_evts: list[SessionRepEvent] = []
    for evt in sorted(session.rep_events, key=lambda r: r.rep_index):
        if evt.rep_index in seen_indices or evt.rep_index < 1 or evt.rep_index > completed:
            continue
        seen_indices.add(evt.rep_index)
        unique_evts.append(evt)
        if len(unique_evts) >= completed:
            break

    verified_within = 0
    verified_outside = 0
    evt_unverified = 0
    for evt in unique_evts:
        rep_status = _classify_rep_rom_status(
            client_within_rom=bool(evt.within_clinician_rom),
            peak_flexion_deg=evt.peak_flexion_deg,
            peak_extension_deg=evt.peak_extension_deg,
            plan=plan,
        )
        if rep_status == "verified_within_rom":
            verified_within += 1
        elif rep_status == "verified_outside_rom":
            verified_outside += 1
        else:
            evt_unverified += 1

    missing_events = max(0, completed - len(unique_evts))
    return (verified_within, verified_outside, evt_unverified + missing_events)


def serialize_session(db: Session, session: ExerciseSession) -> ExerciseSessionResponse:
    ex = db.get(Exercise, session.exercise_id)
    plan = db.get(ExercisePlan, session.plan_id)
    compliant_reps, out_of_range_reps, unverified_reps = _compute_session_rep_counts(session, plan)
    rep_events = [
        RepEventResponse(
            id=item.id,
            rep_index=item.rep_index,
            started_ms=item.started_ms,
            ended_ms=item.ended_ms,
            duration_ms=item.duration_ms,
            peak_flexion_deg=item.peak_flexion_deg,
            peak_extension_deg=item.peak_extension_deg,
            rom_span_deg=item.rom_span_deg,
            within_clinician_rom=(
                _classify_rep_rom_status(
                    client_within_rom=bool(item.within_clinician_rom),
                    peak_flexion_deg=item.peak_flexion_deg,
                    peak_extension_deg=item.peak_extension_deg,
                    plan=plan,
                )
                == "verified_within_rom"
            ),
            compliance_status=_classify_rep_rom_status(
                client_within_rom=bool(item.within_clinician_rom),
                peak_flexion_deg=item.peak_flexion_deg,
                peak_extension_deg=item.peak_extension_deg,
                plan=plan,
            ),
        )
        for item in sorted(session.rep_events, key=lambda r: r.rep_index)
    ]
    flags = [
        ClinicianFlagResponse.model_validate(flag)
        for flag in sorted(session.flags, key=lambda f: f.created_at, reverse=True)
    ]
    sorted_jobs = sorted(session.inference_jobs, key=lambda j: j.created_at, reverse=True)
    latest_job = serialize_inference_job(sorted_jobs[0]) if sorted_jobs else None
    latest_predictions = latest_job.predictions if latest_job else []
    return ExerciseSessionResponse(
        id=session.id,
        case_id=session.case_id,
        patient_id=session.patient_id,
        plan_id=session.plan_id,
        plan_version_number=session.plan_version_number,
        plan_exercise_id=session.plan_exercise_id,
        exercise_id=session.exercise_id,
        exercise_slug=ex.slug if ex else "unknown",
        exercise_name=ex.name if ex else "Unknown Exercise",
        affected_side=session.affected_side,  # type: ignore[arg-type]
        capture_protocol=session.capture_protocol,
        preprocessing_version=session.preprocessing_version,
        input_source=session.input_source,  # type: ignore[arg-type]
        is_demo_session=bool(session.is_demo_session),
        status=session.status,  # type: ignore[arg-type]
        started_at=session.started_at,
        completed_at=session.completed_at,
        duration_seconds=session.duration_seconds,
        frame_count=session.frame_count,
        valid_frame_count=session.valid_frame_count,
        dropped_frame_count=session.dropped_frame_count,
        tracking_completeness_ratio=session.tracking_completeness_ratio,
        tracking_quality_score=session.tracking_quality_score,
        is_valid_comparable=session.is_valid_comparable,
        comparability_note=session.comparability_note,
        calibration_neutral_deg=session.calibration_neutral_deg,
        calibration_std_deg=session.calibration_std_deg,
        completed_reps=session.completed_reps,
        compliant_reps=compliant_reps,
        out_of_range_reps=out_of_range_reps,
        unverified_reps=unverified_reps,
        prescribed_reps=session.prescribed_reps,
        adherence_ratio=session.adherence_ratio,
        measured_rom_min_deg=session.measured_rom_min_deg,
        measured_rom_max_deg=session.measured_rom_max_deg,
        measured_rom_span_deg=session.measured_rom_span_deg,
        patient_pain_score=session.patient_pain_score,
        patient_pain_notes=session.patient_pain_notes,
        stopped_early=session.stopped_early,
        stop_reason=session.stop_reason,
        analysis_status=session.analysis_status,
        analysis_feature_version=session.analysis_feature_version,
        movement_model_status=session.movement_model_status,
        analyzed_at=session.analyzed_at,
        rep_events=rep_events,
        flags=flags,
        latest_inference_job=latest_job,
        model_predictions=latest_predictions,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


def create_exercise_session(
    db: Session,
    case: WristCase,
    actor: User,
    payload: SessionCreateRequest,
    now_utc: datetime | None = None,
) -> ExerciseSession:
    if case.patient_id != actor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owning patient may record an exercise session for this case.",
        )

    if payload.idempotency_key:
        existing = db.scalar(
            select(ExerciseSession)
            .options(
                selectinload(ExerciseSession.rep_events),
                selectinload(ExerciseSession.flags),
            )
            .where(
                ExerciseSession.patient_id == actor.id,
                ExerciseSession.case_id == case.id,
                ExerciseSession.idempotency_key == payload.idempotency_key,
            )
        )
        if existing is not None:
            if (
                existing.plan_id != payload.plan_id
                or existing.plan_exercise_id != payload.plan_exercise_id
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency key already used for a different plan or exercise.",
                )
            return existing

    plan = db.scalar(
        select(ExercisePlan)
        .options(selectinload(ExercisePlan.items).selectinload(PlanExercise.exercise))
        .where(ExercisePlan.id == payload.plan_id)
    )
    if plan is None or plan.case_id != case.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exercise plan not found for this wrist case.",
        )

    if plan.status not in {"active", "ready_from_prescription"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot start session: plan v{plan.version_number} is '{plan.status}', "
                "not ready/active for execution."
            ),
        )

    if plan.plan_source == "demo_prescription" and not actor.is_demo_account:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo prescription plans cannot be executed on non-demo patient accounts.",
        )

    if plan.plan_source in {"recorded_prescription", "demo_prescription"}:
        reasons = json.loads(plan.clarification_reasons_json or "[]")
        if reasons:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot start session while prescription clarification remains unresolved.",
            )
        if not plan.prescription_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Prescription-organized plan is missing its source prescription record.",
            )
        rx = db.get(RehabilitationPrescription, plan.prescription_id)
        if rx is None or rx.case_id != case.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Source prescription record for this plan could not be verified.",
            )
        if rx.clearance_status != "cleared_to_start":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Prescription clearance status is '{rx.clearance_status}', "
                    "not cleared to start."
                ),
            )
        if rx.prescribed_side in {"left", "right"} and payload.affected_side != rx.prescribed_side:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Session affected_side '{payload.affected_side}' conflicts with "
                    f"prescription side '{rx.prescribed_side}'."
                ),
            )

    if (
        payload.plan_version_number is not None
        and payload.plan_version_number != plan.version_number
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Plan version mismatch: requested v{payload.plan_version_number}, "
                f"active plan is v{plan.version_number}."
            ),
        )

    effective_tz = plan.schedule_timezone or actor.timezone or "UTC"
    today = resolve_schedule_date(effective_tz, now_utc=now_utc)
    if plan.effective_start_date is not None and today < plan.effective_start_date:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Plan v{plan.version_number} does not start until {plan.effective_start_date}.",
        )
    if plan.effective_end_date is not None and today > plan.effective_end_date:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Plan v{plan.version_number} expired on {plan.effective_end_date}.",
        )

    plan_item = next((item for item in plan.items if item.id == payload.plan_exercise_id), None)
    if plan_item is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Specified plan_exercise_id does not belong to the active plan.",
        )

    if payload.exercise_id is not None and payload.exercise_id != plan_item.exercise_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="exercise_id does not match the prescribed plan item.",
        )

    if plan_item.exercise.tracking_support_status != "supported":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Exercise '{plan_item.exercise.name}' does not support landmark tracking.",
        )

    if case.affected_side in {"left", "right"} and payload.affected_side != case.affected_side:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Session affected_side '{payload.affected_side}' does not match case "
                f"affected_side '{case.affected_side}'."
            ),
        )

    prescribed_reps = plan_item.sets * plan_item.reps_per_set
    session = ExerciseSession(
        case_id=case.id,
        patient_id=actor.id,
        plan_id=plan.id,
        plan_version_number=plan.version_number,
        plan_exercise_id=plan_item.id,
        exercise_id=plan_item.exercise_id,
        affected_side=payload.affected_side,
        capture_protocol=payload.capture_protocol,
        preprocessing_version="wrist_sagittal_iso_v1",
        input_source=payload.input_source,
        is_demo_session=bool(actor.is_demo_account or plan.plan_source == "demo_prescription"),
        status="in_progress",
        idempotency_key=payload.idempotency_key,
        prescribed_reps=prescribed_reps,
        analysis_status="pending",
        movement_model_status="unavailable",
    )
    db.add(session)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action="session.create",
            resource_type="exercise_session",
            resource_id=session.id,
        )
    )
    db.commit()
    db.expire_all()
    return load_session_or_404(db, session.id)


def _compute_comparability(session: ExerciseSession, plan: ExercisePlan) -> tuple[bool, str]:
    if session.input_source != "live_webcam":
        return (
            False,
            "Recorded replay verification input is excluded from comparable clinical trends.",
        )
    if session.capture_protocol != COMPARABLE_PROTOCOL:
        return (False, f"Incompatible capture protocol '{session.capture_protocol}'.")
    if session.frame_count < 10:
        return (False, f"Insufficient frames recorded ({session.frame_count} < 10).")
    completeness = session.tracking_completeness_ratio or 0.0
    if completeness < plan.flag_completeness_min:
        return (
            False,
            (
                f"Low tracking completeness ({completeness:.0%} < "
                f"{plan.flag_completeness_min:.0%} clinician policy threshold)."
            ),
        )
    return (True, "Compatible live webcam session.")


def upload_session_sequence(
    db: Session,
    session: ExerciseSession,
    actor: User,
    payload: SequenceUploadRequest,
    settings: Settings,
) -> ExerciseSession:
    if session.patient_id != actor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owning patient may upload landmark sequences for this session.",
        )

    frames_data = [
        {
            "timestamp_ms": payload.timestamps_ms[i],
            "valid": payload.valid_mask[i],
            "pose_landmarks": (
                [pt.model_dump(exclude_none=True) for pt in payload.pose_landmarks[i]]
                if payload.pose_landmarks[i] is not None
                else None
            ),
            "hand_landmarks_list": [
                [pt.model_dump(exclude_none=True) for pt in hand]
                for hand in payload.hand_landmarks_list[i]
            ],
        }
        for i in range(len(payload.timestamps_ms))
    ]
    artifact = {
        "schema_version": "wrist_landmark_sequence_v1",
        "session_id": session.id,
        "affected_side": session.affected_side,
        "capture_protocol": payload.capture_protocol,
        "preprocessing_version": payload.preprocessing_version,
        "angle_unit": payload.angle_unit,
        "coordinate_convention": payload.coordinate_convention,
        "frame_width_px": payload.frame_width_px,
        "frame_height_px": payload.frame_height_px,
        "input_mirrored": payload.input_mirrored,
        "neutral_baseline_deg": payload.neutral_baseline_deg,
        "frames": frames_data,
    }
    raw_json_bytes = json.dumps(artifact, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(raw_json_bytes) > MAX_SEQUENCE_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Landmark sequence exceeds max size ({MAX_SEQUENCE_UPLOAD_BYTES} bytes).",
        )

    digest = hashlib.sha256(raw_json_bytes).hexdigest()

    if session.status == "completed":
        if session.sequence_sha256 == digest:
            return session
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot modify landmark sequence after session completion.",
        )

    rel_path = f"sessions/{session.id}.json"
    abs_path = resolve_safe_storage_path(settings.storage_root, rel_path)
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(raw_json_bytes)

    features = compute_sequence_features(
        frames_data,
        frame_width=payload.frame_width_px,
        frame_height=payload.frame_height_px,
        affected_side=session.affected_side,
        neutral_baseline_deg=payload.neutral_baseline_deg,
        input_mirrored=payload.input_mirrored,
    )

    session.sequence_rel_path = rel_path
    session.sequence_sha256 = digest
    session.frame_width_px = payload.frame_width_px
    session.frame_height_px = payload.frame_height_px
    session.frame_count = features["frame_count"]
    session.valid_frame_count = features["valid_frame_count"]
    session.dropped_frame_count = features["dropped_frame_count"]
    session.tracking_completeness_ratio = features["tracking_completeness_ratio"]
    session.tracking_quality_score = features["mean_tracking_quality_score"]
    if len(payload.timestamps_ms) >= 2:
        session.duration_seconds = round(
            (payload.timestamps_ms[-1] - payload.timestamps_ms[0]) / 1000.0, 2
        )
    else:
        session.duration_seconds = 0.0

    if session.measured_rom_min_deg is None:
        session.measured_rom_min_deg = features["measured_rom_min_deg"]
    if session.measured_rom_max_deg is None:
        session.measured_rom_max_deg = features["measured_rom_max_deg"]
    if session.measured_rom_span_deg is None:
        session.measured_rom_span_deg = features["measured_rom_span_deg"]

    session.analysis_feature_version = features["feature_version"]
    session.analysis_summary_json = json.dumps(
        {
            key: features[key]
            for key in (
                "feature_version",
                "angle_unit",
                "frame_count",
                "valid_frame_count",
                "dropped_frame_count",
                "tracking_completeness_ratio",
                "mean_tracking_quality_score",
                "measured_rom_min_deg",
                "measured_rom_max_deg",
                "measured_rom_span_deg",
            )
        }
    )

    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action="session.upload_sequence",
            resource_type="exercise_session",
            resource_id=session.id,
        )
    )
    db.commit()
    db.expire_all()
    return load_session_or_404(db, session.id)


def _upsert_flag(
    db: Session,
    session: ExerciseSession,
    *,
    flag_code: str,
    severity: str,
    title: str,
    evidence_summary: str,
    policy_rule: str,
) -> None:
    existing = db.scalar(
        select(ClinicianReviewFlag).where(
            ClinicianReviewFlag.session_id == session.id,
            ClinicianReviewFlag.flag_code == flag_code,
        )
    )
    if existing is not None:
        existing.severity = severity
        existing.title = title
        existing.evidence_summary = evidence_summary
        existing.policy_rule = policy_rule
        return

    db.add(
        ClinicianReviewFlag(
            case_id=session.case_id,
            session_id=session.id,
            flag_code=flag_code,
            severity=severity,
            title=title,
            evidence_summary=evidence_summary,
            policy_rule=policy_rule,
            status="open",
        )
    )


def _evaluate_flags_idempotent(db: Session, session: ExerciseSession, plan: ExercisePlan) -> None:
    # 1. Patient-reported pain threshold policy
    if (
        session.patient_pain_score is not None
        and session.patient_pain_score >= plan.flag_pain_threshold
    ):
        _upsert_flag(
            db,
            session,
            flag_code="high_pain_reported",
            severity="attention",
            title=f"Patient reported pain {session.patient_pain_score}/10",
            evidence_summary=(
                f"Session pain score {session.patient_pain_score}/10 met or exceeded plan v"
                f"{plan.version_number} pain policy threshold ({plan.flag_pain_threshold}/10)."
            ),
            policy_rule=(
                f"plan_v{plan.version_number}.flag_pain_threshold >= {plan.flag_pain_threshold}"
            ),
        )

    # 2. Excursion beyond clinician-permitted ROM limits (session extrema OR flagged rep events)
    over_max = (
        plan.permitted_rom_max_deg is not None
        and session.measured_rom_max_deg is not None
        and session.measured_rom_max_deg > plan.permitted_rom_max_deg
    )
    under_min = (
        plan.permitted_rom_min_deg is not None
        and session.measured_rom_min_deg is not None
        and session.measured_rom_min_deg < plan.permitted_rom_min_deg
    )
    out_of_range_evts = [
        evt
        for evt in session.rep_events
        if _classify_rep_rom_status(
            client_within_rom=bool(evt.within_clinician_rom),
            peak_flexion_deg=evt.peak_flexion_deg,
            peak_extension_deg=evt.peak_extension_deg,
            plan=plan,
        )
        == "verified_outside_rom"
    ]
    if over_max or under_min or out_of_range_evts:
        rep_note = (
            f" ({len(out_of_range_evts)}/{max(session.completed_reps, len(session.rep_events))} "
            "repetition(s) flagged out of range and excluded from plan adherence)"
            if out_of_range_evts or session.completed_reps > 0
            else ""
        )
        _upsert_flag(
            db,
            session,
            flag_code="rom_exceeded_clinician_limit",
            severity="warning",
            title="Measured angle exceeded clinician-permitted ROM boundary",
            evidence_summary=(
                f"Measured ROM ({session.measured_rom_min_deg}° to "
                f"{session.measured_rom_max_deg}°) extended outside plan v{plan.version_number} "
                f"permitted limits ({plan.permitted_rom_min_deg}° to "
                f"{plan.permitted_rom_max_deg}°){rep_note}."
            ),
            policy_rule=(
                f"plan_v{plan.version_number}.permitted_rom_bounds "
                f"[{plan.permitted_rom_min_deg}, {plan.permitted_rom_max_deg}]"
            ),
        )

    # 3. Low tracking completeness policy
    if (
        session.frame_count > 0
        and (session.tracking_completeness_ratio or 0.0) < plan.flag_completeness_min
    ):
        comp_pct = round((session.tracking_completeness_ratio or 0.0) * 100, 1)
        min_pct = round(plan.flag_completeness_min * 100, 1)
        _upsert_flag(
            db,
            session,
            flag_code="low_tracking_completeness",
            severity="info",
            title=f"Low tracking completeness ({comp_pct}%)",
            evidence_summary=(
                f"Only {session.valid_frame_count}/{session.frame_count} frames ({comp_pct}%) "
                f"passed side-on tracking gates; excluded from comparable baseline."
            ),
            policy_rule=f"plan_v{plan.version_number}.flag_completeness_min >= {min_pct}%",
        )

    # 4. Drop vs established 3-session baseline (beyond uncertainty margin)
    if session.is_valid_comparable and session.measured_rom_span_deg is not None:
        prior_valid = db.scalars(
            select(ExerciseSession)
            .where(
                ExerciseSession.case_id == session.case_id,
                ExerciseSession.exercise_id == session.exercise_id,
                ExerciseSession.affected_side == session.affected_side,
                ExerciseSession.capture_protocol == COMPARABLE_PROTOCOL,
                ExerciseSession.input_source == "live_webcam",
                ExerciseSession.status == "completed",
                ExerciseSession.is_valid_comparable.is_(True),
                ExerciseSession.id != session.id,
                ExerciseSession.measured_rom_span_deg.is_not(None),
            )
            .order_by(ExerciseSession.started_at.asc(), ExerciseSession.created_at.asc())
        ).all()
        if len(prior_valid) >= BASELINE_REQUIRED_SESSIONS:
            baseline_three = prior_valid[:BASELINE_REQUIRED_SESSIONS]
            baseline_span = sum(
                float(s.measured_rom_span_deg or 0.0) for s in baseline_three
            ) / float(BASELINE_REQUIRED_SESSIONS)
            drop_margin = max(plan.flag_rom_drop_deg, MEASUREMENT_UNCERTAINTY_DEG)
            if session.measured_rom_span_deg <= baseline_span - drop_margin:
                _upsert_flag(
                    db,
                    session,
                    flag_code="significant_rom_drop",
                    severity="warning",
                    title="ROM span decreased below established baseline",
                    evidence_summary=(
                        f"Measured ROM span {session.measured_rom_span_deg:.1f}° is "
                        f"{baseline_span - session.measured_rom_span_deg:.1f}° below the "
                        f"3-session baseline mean ({baseline_span:.1f}°), exceeding the "
                        f"{drop_margin:.1f}° policy + uncertainty threshold."
                    ),
                    policy_rule=(
                        f"plan_v{plan.version_number}.flag_rom_drop_deg >= {drop_margin:.1f}° "
                        f"(uncertainty ±{MEASUREMENT_UNCERTAINTY_DEG:.1f}°)"
                    ),
                )


def complete_exercise_session(
    db: Session,
    session: ExerciseSession,
    actor: User,
    payload: SessionCompleteRequest,
) -> ExerciseSession:
    if session.patient_id != actor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owning patient may complete this exercise session.",
        )

    # Idempotent completion check
    if session.status == "completed":
        return session

    if session.sequence_rel_path is None and not payload.stopped_early:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Upload a landmark sequence before completing a session (unless stopped early).",
        )

    plan = db.get(ExercisePlan, session.plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan missing.")

    session.completed_reps = payload.completed_reps
    if payload.measured_rom_min_deg is not None:
        session.measured_rom_min_deg = round(payload.measured_rom_min_deg, 2)
    if payload.measured_rom_max_deg is not None:
        session.measured_rom_max_deg = round(payload.measured_rom_max_deg, 2)
    if session.measured_rom_min_deg is not None and session.measured_rom_max_deg is not None:
        session.measured_rom_span_deg = round(
            session.measured_rom_max_deg - session.measured_rom_min_deg, 2
        )

    session.calibration_neutral_deg = payload.calibration_neutral_deg
    session.calibration_std_deg = payload.calibration_std_deg
    session.patient_pain_score = payload.patient_pain_score
    session.patient_pain_notes = payload.patient_pain_notes
    session.stopped_early = payload.stopped_early
    session.stop_reason = payload.stop_reason

    is_comp, comp_note = _compute_comparability(session, plan)
    session.is_valid_comparable = is_comp
    session.comparability_note = comp_note
    session.status = "completed"
    session.completed_at = datetime.now(UTC)

    # Persist rep events idempotently, enforcing server-side clinician ROM bounds check.
    existing_indices = {evt.rep_index for evt in session.rep_events}
    for evt_in in payload.rep_events:
        if evt_in.rep_index in existing_indices:
            continue
        span = (
            round(evt_in.peak_flexion_deg - evt_in.peak_extension_deg, 2)
            if evt_in.peak_flexion_deg is not None and evt_in.peak_extension_deg is not None
            else None
        )
        evt_within_plan = _is_rep_within_plan(
            client_within_rom=bool(evt_in.within_clinician_rom),
            peak_flexion_deg=evt_in.peak_flexion_deg,
            peak_extension_deg=evt_in.peak_extension_deg,
            plan=plan,
        )
        evt_row = SessionRepEvent(
            session_id=session.id,
            rep_index=evt_in.rep_index,
            started_ms=evt_in.started_ms,
            ended_ms=evt_in.ended_ms,
            duration_ms=evt_in.ended_ms - evt_in.started_ms,
            peak_flexion_deg=evt_in.peak_flexion_deg,
            peak_extension_deg=evt_in.peak_extension_deg,
            rom_span_deg=span,
            within_clinician_rom=evt_within_plan,
        )
        db.add(evt_row)
        session.rep_events.append(evt_row)

    compliant_reps, _, _ = _compute_session_rep_counts(session, plan)
    session.adherence_ratio = (
        round(compliant_reps / session.prescribed_reps, 4) if session.prescribed_reps > 0 else 1.0
    )

    db.flush()
    _evaluate_flags_idempotent(db, session, plan)
    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action="session.complete",
            resource_type="exercise_session",
            resource_id=session.id,
        )
    )
    db.commit()
    db.expire_all()
    return load_session_or_404(db, session.id)


def analyze_exercise_session(
    db: Session,
    session: ExerciseSession,
    actor: User,
    settings: Settings,
) -> ExerciseSession:
    if session.sequence_rel_path is None:
        session.analysis_status = "unavailable"
        session.movement_model_status = "unavailable"
        session.analyzed_at = datetime.now(UTC)
        db.commit()
        db.expire_all()
        return load_session_or_404(db, session.id)

    abs_path: Path = resolve_safe_storage_path(settings.storage_root, session.sequence_rel_path)
    if not abs_path.exists():
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored landmark sequence file is missing.",
        )

    raw_bytes = abs_path.read_bytes()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if session.sequence_sha256 and actual_sha != session.sequence_sha256:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored landmark sequence checksum mismatch.",
        )

    artifact = json.loads(raw_bytes.decode("utf-8"))
    features = compute_sequence_features(
        artifact["frames"],
        frame_width=int(artifact["frame_width_px"]),
        frame_height=int(artifact["frame_height_px"]),
        affected_side=session.affected_side,
        neutral_baseline_deg=artifact.get("neutral_baseline_deg"),
        input_mirrored=bool(artifact.get("input_mirrored", False)),
    )

    session.frame_count = features["frame_count"]
    session.valid_frame_count = features["valid_frame_count"]
    session.dropped_frame_count = features["dropped_frame_count"]
    session.tracking_completeness_ratio = features["tracking_completeness_ratio"]
    session.tracking_quality_score = features["mean_tracking_quality_score"]
    if session.measured_rom_min_deg is None:
        session.measured_rom_min_deg = features["measured_rom_min_deg"]
    if session.measured_rom_max_deg is None:
        session.measured_rom_max_deg = features["measured_rom_max_deg"]
    if (
        session.measured_rom_span_deg is None
        and session.measured_rom_min_deg is not None
        and session.measured_rom_max_deg is not None
    ):
        session.measured_rom_span_deg = round(
            session.measured_rom_max_deg - session.measured_rom_min_deg, 2
        )

    plan = db.get(ExercisePlan, session.plan_id)
    if plan is not None:
        is_comp, comp_note = _compute_comparability(session, plan)
        session.is_valid_comparable = is_comp
        session.comparability_note = comp_note
        _evaluate_flags_idempotent(db, session, plan)

    session.analysis_status = "completed"
    session.analysis_feature_version = features["feature_version"]
    session.analysis_summary_json = json.dumps(
        {
            key: features[key]
            for key in (
                "feature_version",
                "angle_unit",
                "frame_count",
                "valid_frame_count",
                "dropped_frame_count",
                "tracking_completeness_ratio",
                "mean_tracking_quality_score",
                "measured_rom_min_deg",
                "measured_rom_max_deg",
                "measured_rom_span_deg",
            )
        }
    )
    session.analyzed_at = datetime.now(UTC)

    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action="session.analyze",
            resource_type="exercise_session",
            resource_id=session.id,
        )
    )
    db.commit()
    db.expire_all()
    return load_session_or_404(db, session.id)


def enqueue_or_get_movement_inference_job(
    db: Session,
    session: ExerciseSession,
    actor: User,
    settings: Settings,
    queue: MovementJobQueue,
    session_factory: sessionmaker[Session],
    *,
    idempotency_key: str | None = None,
) -> MovementInferenceJob:
    """Create or idempotently reuse a bounded background ONNX movement inference job."""
    recover_stale_movement_jobs(db, settings, queue=queue, session_factory=session_factory)
    if idempotency_key:
        existing_idem = db.scalar(
            select(MovementInferenceJob)
            .options(selectinload(MovementInferenceJob.predictions))
            .where(
                MovementInferenceJob.session_id == session.id,
                MovementInferenceJob.idempotency_key == idempotency_key,
            )
        )
        if existing_idem is not None:
            return existing_idem

    active = db.scalar(
        select(MovementInferenceJob)
        .options(selectinload(MovementInferenceJob.predictions))
        .where(
            MovementInferenceJob.session_id == session.id,
            MovementInferenceJob.status.in_(["queued", "running"]),
        )
        .order_by(MovementInferenceJob.created_at.desc())
    )
    if active is not None:
        return active

    # If the session sequence is missing, record honest failed status cleanly
    if session.sequence_rel_path is None:
        job = MovementInferenceJob(
            session_id=session.id,
            requested_by_id=actor.id,
            idempotency_key=idempotency_key,
            status="failed",
            timeout_seconds=settings.movement_inference_timeout_seconds,
            error_message="Cannot run movement inference: no landmark sequence uploaded.",
            completed_at=datetime.now(UTC),
        )
        session.movement_model_status = "failed"
        db.add(job)
        db.commit()
        db.expire_all()
        return db.scalar(
            select(MovementInferenceJob)
            .options(selectinload(MovementInferenceJob.predictions))
            .where(MovementInferenceJob.id == job.id)
        )  # type: ignore[return-value]

    avail_status, unavailable_reason = check_movement_model_availability(settings)
    if avail_status != "available":
        # Reuse existing unavailable record when no idempotency key requires a new row
        if not idempotency_key:
            prior_unavail = db.scalar(
                select(MovementInferenceJob)
                .options(selectinload(MovementInferenceJob.predictions))
                .where(
                    MovementInferenceJob.session_id == session.id,
                    MovementInferenceJob.status == "unavailable",
                )
                .order_by(MovementInferenceJob.created_at.desc())
            )
            if prior_unavail is not None:
                return prior_unavail

        job = MovementInferenceJob(
            session_id=session.id,
            requested_by_id=actor.id,
            idempotency_key=idempotency_key,
            status="unavailable",
            timeout_seconds=settings.movement_inference_timeout_seconds,
            error_message=unavailable_reason or "Movement ONNX models unavailable.",
            completed_at=datetime.now(UTC),
        )
        session.movement_model_status = "unavailable"
        db.add(job)
        db.commit()
        db.expire_all()
        return db.scalar(
            select(MovementInferenceJob)
            .options(selectinload(MovementInferenceJob.predictions))
            .where(MovementInferenceJob.id == job.id)
        )  # type: ignore[return-value]

    # Reuse existing completed job when no new idempotency key is requested
    if not idempotency_key:
        prior_completed = db.scalar(
            select(MovementInferenceJob)
            .options(selectinload(MovementInferenceJob.predictions))
            .where(
                MovementInferenceJob.session_id == session.id,
                MovementInferenceJob.status == "completed",
            )
            .order_by(MovementInferenceJob.created_at.desc())
        )
        if prior_completed is not None:
            return prior_completed

    if queue.active_or_queued_count(db) >= settings.movement_max_queued_jobs:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Movement inference queue is temporarily full. Please retry shortly.",
        )

    job = MovementInferenceJob(
        session_id=session.id,
        requested_by_id=actor.id,
        idempotency_key=idempotency_key,
        status="queued",
        timeout_seconds=settings.movement_inference_timeout_seconds,
    )
    session.movement_model_status = "queued"
    db.add(job)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action="session.queue_movement_inference",
            resource_type="movement_inference_job",
            resource_id=job.id,
        )
    )
    db.commit()
    job_id = job.id
    queue.submit_inference(job_id, session_factory, settings)

    db.expire_all()
    return db.scalar(
        select(MovementInferenceJob)
        .options(selectinload(MovementInferenceJob.predictions))
        .where(MovementInferenceJob.id == job_id)
    )  # type: ignore[return-value]


def build_case_functional_trend(
    db: Session,
    case: WristCase,
    *,
    exercise_id: str | None = None,
    affected_side: str | None = None,
) -> CaseFunctionalTrendResponse:
    completed_all = db.scalars(
        select(ExerciseSession)
        .options(
            selectinload(ExerciseSession.rep_events),
            selectinload(ExerciseSession.flags),
        )
        .where(
            ExerciseSession.case_id == case.id,
            ExerciseSession.status == "completed",
        )
        .order_by(ExerciseSession.started_at.asc(), ExerciseSession.created_at.asc())
    ).all()

    target_exercise_id = exercise_id
    if target_exercise_id is None and completed_all:
        target_exercise_id = completed_all[-1].exercise_id

    target_side = affected_side
    if target_side is None:
        if completed_all:
            target_side = completed_all[-1].affected_side
        elif case.affected_side in {"left", "right"}:
            target_side = case.affected_side
        else:
            target_side = "unknown"

    exercise_name = None
    if target_exercise_id:
        ex = db.get(Exercise, target_exercise_id)
        if ex:
            exercise_name = ex.name

    # Filter strictly compatible exercise, side, and protocol (never mix incompatible data)
    scoped = [
        s
        for s in completed_all
        if (target_exercise_id is None or s.exercise_id == target_exercise_id)
        and (target_side == "unknown" or s.affected_side == target_side)
    ]

    comparable = [
        s for s in scoped if s.is_valid_comparable and s.measured_rom_span_deg is not None
    ]
    excluded = [s for s in scoped if s not in comparable]

    baseline_summary: TrendBaselineSummary | None = None
    latest_change: TrendMeasurementChange | None = None
    baseline_status: str = "insufficient_baseline_data"

    if len(comparable) >= BASELINE_REQUIRED_SESSIONS:
        baseline_status = "established"
        first_three = comparable[:BASELINE_REQUIRED_SESSIONS]
        mean_span = round(
            sum(float(s.measured_rom_span_deg or 0.0) for s in first_three)
            / BASELINE_REQUIRED_SESSIONS,
            2,
        )
        mins = [s.measured_rom_min_deg for s in first_three if s.measured_rom_min_deg is not None]
        maxs = [s.measured_rom_max_deg for s in first_three if s.measured_rom_max_deg is not None]
        mean_min = round(sum(mins) / len(mins), 2) if mins else None
        mean_max = round(sum(maxs) / len(maxs), 2) if maxs else None
        mean_pain = round(
            sum(float(s.patient_pain_score or 0.0) for s in first_three)
            / BASELINE_REQUIRED_SESSIONS,
            2,
        )
        mean_adherence = round(
            sum(float(s.adherence_ratio or 0.0) for s in first_three) / BASELINE_REQUIRED_SESSIONS,
            4,
        )
        baseline_summary = TrendBaselineSummary(
            session_ids=[s.id for s in first_three],
            session_count=len(first_three),
            mean_rom_span_deg=mean_span,
            mean_rom_min_deg=mean_min,
            mean_rom_max_deg=mean_max,
            mean_pain_score=mean_pain,
            mean_adherence_ratio=mean_adherence,
        )

        latest = comparable[-1]
        rom_delta = round(float(latest.measured_rom_span_deg or 0.0) - mean_span, 2)
        pain_delta = round(float(latest.patient_pain_score or 0.0) - mean_pain, 2)
        adh_delta = round(float(latest.adherence_ratio or 0.0) - mean_adherence, 4)

        if abs(rom_delta) <= MEASUREMENT_UNCERTAINTY_DEG:
            category = "within_measurement_uncertainty"
        elif rom_delta > MEASUREMENT_UNCERTAINTY_DEG:
            category = "measured_rom_increase"
        else:
            category = "measured_rom_decrease"

        latest_change = TrendMeasurementChange(
            latest_session_id=latest.id,
            rom_span_change_deg=rom_delta,
            pain_score_change=pain_delta,
            adherence_ratio_change=adh_delta,
            rom_uncertainty_deg=MEASUREMENT_UNCERTAINTY_DEG,
            descriptive_rom_change=category,  # type: ignore[arg-type]
            change_rule_explanation=(
                f"Descriptive ROM change compares latest valid session "
                f"({latest.measured_rom_span_deg}°) to the first-3-session baseline mean "
                f"({mean_span}°) using a ±{MEASUREMENT_UNCERTAINTY_DEG}° sagittal uncertainty "
                "threshold. Measures functional ROM only, never bone union."
            ),
        )

    open_flags_count = db.scalars(
        select(ClinicianReviewFlag).where(
            ClinicianReviewFlag.case_id == case.id,
            ClinicianReviewFlag.status == "open",
        )
    ).all()

    return CaseFunctionalTrendResponse(
        case_id=case.id,
        case_title=case.title,
        exercise_id=target_exercise_id,
        exercise_name=exercise_name,
        affected_side=target_side,
        capture_protocol=COMPARABLE_PROTOCOL,
        total_completed_sessions=len(scoped),
        comparable_session_count=len(comparable),
        excluded_session_count=len(excluded),
        baseline_required_sessions=BASELINE_REQUIRED_SESSIONS,
        baseline_status=baseline_status,  # type: ignore[arg-type]
        baseline=baseline_summary,
        latest_change=latest_change,
        comparable_sessions=[serialize_session(db, s) for s in comparable],
        excluded_sessions=[serialize_session(db, s) for s in excluded],
        open_flags_count=len(open_flags_count),
        clinical_notice=(
            "Measured ROM, adherence, and pain track functional rehabilitation only. They do not "
            "measure fracture union, healing percentage, or return-to-activity clearance."
        ),
        outcome_forecasting_status="unavailable",
    )


def review_clinician_flag(
    db: Session,
    flag: ClinicianReviewFlag,
    actor: User,
    payload: FlagReviewRequest,
) -> ClinicianReviewFlag:
    flag.status = payload.status
    flag.reviewed_by_id = actor.id
    flag.reviewed_at = datetime.now(UTC)
    if payload.clinician_notes is not None:
        flag.clinician_notes = payload.clinician_notes
    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action=f"flag.{payload.status}",
            resource_type="clinician_review_flag",
            resource_id=flag.id,
        )
    )
    db.commit()
    db.refresh(flag)
    return flag
