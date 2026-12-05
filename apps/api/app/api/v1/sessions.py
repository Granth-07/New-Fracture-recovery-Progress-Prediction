from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import AuthContext, get_auth_context, get_db, get_settings_dep, require_roles
from app.api.v1.cases import _assert_case_read_access, _is_clinician_assigned, _load_case_or_404
from app.core.config import Settings
from app.models.session import ClinicianReviewFlag, ExerciseSession, MovementInferenceJob
from app.schemas.session import (
    CaseFunctionalTrendResponse,
    ClinicianFlagResponse,
    ExerciseSessionResponse,
    FlagReviewRequest,
    InferenceRequest,
    MovementInferenceJobResponse,
    SequenceUploadRequest,
    SessionCompleteRequest,
    SessionCreateRequest,
)
from app.services.deletion import delete_session_with_files
from app.services.movement_jobs import recover_stale_movement_jobs
from app.services.sessions import (
    analyze_exercise_session,
    build_case_functional_trend,
    complete_exercise_session,
    create_exercise_session,
    enqueue_or_get_movement_inference_job,
    load_session_or_404,
    review_clinician_flag,
    serialize_inference_job,
    serialize_session,
    upload_session_sequence,
)

router = APIRouter(tags=["sessions", "progress"])


@router.post(
    "/sessions",
    response_model=ExerciseSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a tracked exercise session against an active clinician-approved plan",
)
def create_session_route(
    payload: SessionCreateRequest,
    auth: AuthContext = Depends(require_roles("patient")),
    db: Session = Depends(get_db),
) -> ExerciseSessionResponse:
    case = _load_case_or_404(db, payload.case_id)
    session = create_exercise_session(db, case, auth.user, payload)
    return serialize_session(db, session)


@router.get(
    "/cases/{case_id}/sessions",
    response_model=list[ExerciseSessionResponse],
    summary="List recorded exercise sessions for a wrist case",
)
def list_case_sessions(
    case_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[ExerciseSessionResponse]:
    case = _load_case_or_404(db, case_id)
    _assert_case_read_access(db, case, auth.user)
    sessions = db.scalars(
        select(ExerciseSession)
        .options(
            selectinload(ExerciseSession.rep_events),
            selectinload(ExerciseSession.flags),
        )
        .where(ExerciseSession.case_id == case.id)
        .order_by(ExerciseSession.started_at.desc(), ExerciseSession.created_at.desc())
    ).all()
    return [serialize_session(db, item) for item in sessions]


@router.get(
    "/sessions/{session_id}",
    response_model=ExerciseSessionResponse,
    summary="Get an exercise session with rep events and review flags",
)
def get_session_route(
    session_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> ExerciseSessionResponse:
    session = load_session_or_404(db, session_id)
    case = _load_case_or_404(db, session.case_id)
    _assert_case_read_access(db, case, auth.user)
    return serialize_session(db, session)


@router.post(
    "/sessions/{session_id}/sequence",
    response_model=ExerciseSessionResponse,
    summary="Upload bounded validated landmark sequence JSON (no raw video retained)",
)
def upload_sequence_route(
    session_id: str,
    payload: SequenceUploadRequest,
    auth: AuthContext = Depends(require_roles("patient")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> ExerciseSessionResponse:
    session = load_session_or_404(db, session_id)
    updated = upload_session_sequence(db, session, auth.user, payload, settings)
    return serialize_session(db, updated)


@router.post(
    "/sessions/{session_id}/complete",
    response_model=ExerciseSessionResponse,
    summary="Idempotently complete an exercise session with ROM, pain, and adherence",
)
def complete_session_route(
    session_id: str,
    payload: SessionCompleteRequest,
    auth: AuthContext = Depends(require_roles("patient")),
    db: Session = Depends(get_db),
) -> ExerciseSessionResponse:
    session = load_session_or_404(db, session_id)
    updated = complete_exercise_session(db, session, auth.user, payload)
    return serialize_session(db, updated)


@router.post(
    "/sessions/{session_id}/analyze",
    response_model=ExerciseSessionResponse,
    summary="Idempotently compute Python features, review flags, and trigger ONNX model inference",
)
def analyze_session_route(
    session_id: str,
    request: Request,
    idempotency_key: str | None = Query(default=None, max_length=64),
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> ExerciseSessionResponse:
    session = load_session_or_404(db, session_id)
    case = _load_case_or_404(db, session.case_id)
    _assert_case_read_access(db, case, auth.user)
    updated = analyze_exercise_session(db, session, auth.user, settings)
    enqueue_or_get_movement_inference_job(
        db,
        updated,
        auth.user,
        settings,
        request.app.state.movement_job_queue,
        request.app.state.db_session_factory,
        idempotency_key=idempotency_key,
    )
    refreshed = load_session_or_404(db, session.id)
    return serialize_session(db, refreshed)


@router.post(
    "/sessions/{session_id}/inference",
    response_model=MovementInferenceJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue or idempotently retrieve a post-session ONNX model inference job",
)
def queue_session_inference_route(
    session_id: str,
    request: Request,
    payload: InferenceRequest | None = None,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> MovementInferenceJobResponse:
    session = load_session_or_404(db, session_id)
    case = _load_case_or_404(db, session.case_id)
    _assert_case_read_access(db, case, auth.user)
    job = enqueue_or_get_movement_inference_job(
        db,
        session,
        auth.user,
        settings,
        request.app.state.movement_job_queue,
        request.app.state.db_session_factory,
        idempotency_key=payload.idempotency_key if payload else None,
    )
    return serialize_inference_job(job)


@router.get(
    "/sessions/{session_id}/inference",
    response_model=list[MovementInferenceJobResponse],
    summary="List ONNX model inference jobs and per-model predictions for a session",
)
def list_session_inference_jobs_route(
    session_id: str,
    request: Request,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> list[MovementInferenceJobResponse]:
    session = load_session_or_404(db, session_id)
    case = _load_case_or_404(db, session.case_id)
    _assert_case_read_access(db, case, auth.user)
    recover_stale_movement_jobs(
        db,
        settings,
        queue=request.app.state.movement_job_queue,
        session_factory=request.app.state.db_session_factory,
    )
    jobs = db.scalars(
        select(MovementInferenceJob)
        .options(selectinload(MovementInferenceJob.predictions))
        .where(MovementInferenceJob.session_id == session.id)
        .order_by(MovementInferenceJob.created_at.desc())
    ).all()
    return [serialize_inference_job(job) for job in jobs]


@router.get(
    "/cases/{case_id}/trend",
    response_model=CaseFunctionalTrendResponse,
    summary="Get comparable functional trends and 3-session baseline for a wrist case",
)
def get_case_trend_route(
    case_id: str,
    exercise_id: str | None = Query(default=None),
    affected_side: str | None = Query(default=None),
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> CaseFunctionalTrendResponse:
    case = _load_case_or_404(db, case_id)
    _assert_case_read_access(db, case, auth.user)
    return build_case_functional_trend(
        db,
        case,
        exercise_id=exercise_id,
        affected_side=affected_side,
    )


@router.get(
    "/cases/{case_id}/flags",
    response_model=list[ClinicianFlagResponse],
    summary="List clinician review flags for a wrist case",
)
def list_case_flags_route(
    case_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[ClinicianFlagResponse]:
    case = _load_case_or_404(db, case_id)
    _assert_case_read_access(db, case, auth.user)
    flags = db.scalars(
        select(ClinicianReviewFlag)
        .where(ClinicianReviewFlag.case_id == case.id)
        .order_by(ClinicianReviewFlag.created_at.desc())
    ).all()
    return [ClinicianFlagResponse.model_validate(item) for item in flags]


@router.patch(
    "/flags/{flag_id}",
    response_model=ClinicianFlagResponse,
    summary="Assigned clinician acknowledges or resolves a review flag (does not alter plan)",
)
def review_flag_route(
    flag_id: str,
    payload: FlagReviewRequest,
    auth: AuthContext = Depends(require_roles("clinician")),
    db: Session = Depends(get_db),
) -> ClinicianFlagResponse:
    flag = db.get(ClinicianReviewFlag, flag_id)
    if flag is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Clinician review flag not found.",
        )
    if not _is_clinician_assigned(db, flag.case_id, auth.user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an assigned clinician may acknowledge or resolve review flags.",
        )
    updated = review_clinician_flag(db, flag, auth.user, payload)
    return ClinicianFlagResponse.model_validate(updated)


@router.delete(
    "/sessions/{session_id}",
    summary="Owning patient or admin permanently deletes a session and its landmark sequence",
)
def delete_session_route(
    session_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, int | str]:
    session = load_session_or_404(db, session_id)
    case = _load_case_or_404(db, session.case_id)
    is_owner = auth.user.role == "patient" and case.patient_id == auth.user.id
    if not (is_owner or auth.user.role == "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owning patient or an administrator may delete this session.",
        )
    summary = delete_session_with_files(db, session, auth.user, settings)
    return {
        "status": "deleted",
        "session_id": session_id,
        "deleted_sessions": summary.deleted_sessions,
        "removed_files": summary.removed_files,
    }
