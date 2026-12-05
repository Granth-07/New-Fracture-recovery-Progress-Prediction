import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, get_db, get_settings_dep, require_roles
from app.api.v1.cases import _is_clinician_assigned
from app.core.config import Settings
from app.models.case import (
    AuditEvent,
    ClinicianAnnotation,
    ScanAnalysis,
    WristCase,
    XrayScan,
)
from app.schemas.analysis import (
    ClinicianAnnotationCreateRequest,
    ClinicianAnnotationResponse,
    ReviewAnalysisRequest,
    ScanAnalysisResponse,
)
from app.services.xray_inference import load_xray_model_bundle
from app.services.xray_jobs import XrayJobQueue, recover_stale_xray_jobs

router = APIRouter(tags=["scan-analyses", "clinician-annotations"])


def _load_scan_and_case_or_404(db: Session, scan_id: str) -> tuple[XrayScan, WristCase]:
    scan = db.get(XrayScan, scan_id)
    if scan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scan not found.")
    case = db.get(WristCase, scan.case_id)
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found.")
    return scan, case


def _assert_scan_read_or_trigger_access(
    db: Session, case: WristCase, auth: AuthContext
) -> None:
    is_owner = auth.user.role == "patient" and case.patient_id == auth.user.id
    is_assigned = auth.user.role == "clinician" and _is_clinician_assigned(
        db, case.id, auth.user.id
    )
    if not (is_owner or is_assigned):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access analyses for this scan.",
        )


def _serialize_analysis(record: ScanAnalysis) -> ScanAnalysisResponse:
    class_scores = json.loads(record.class_scores_json) if record.class_scores_json else None
    limitations = json.loads(record.limitations_json) if record.limitations_json else []
    return ScanAnalysisResponse(
        id=record.id,
        scan_id=record.scan_id,
        case_id=record.case_id,
        status=record.status,  # type: ignore[arg-type]
        task_name=record.task_name,
        model_id=record.model_id,
        model_version=record.model_version,
        preprocessing_version=record.preprocessing_version,
        localization_status="unavailable",
        predicted_label=record.predicted_label,
        class_scores=class_scores,
        max_score=record.max_score,
        normalized_entropy=record.normalized_entropy,
        is_uncertain=record.is_uncertain,
        uncertainty_reason=record.uncertainty_reason,
        limitations=limitations,
        error_message=record.error_message,
        review_status=record.review_status,  # type: ignore[arg-type]
        reviewed_by_id=record.reviewed_by_id,
        reviewed_at=record.reviewed_at,
        clinician_override_label=record.clinician_override_label,
        clinician_review_notes=record.clinician_review_notes,
        created_at=record.created_at,
        started_at=record.started_at,
        completed_at=record.completed_at,
    )


@router.post(
    "/scans/{scan_id}/analyses",
    response_model=ScanAnalysisResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue an experimental X-ray classification job for a private scan",
)
def trigger_scan_analysis(
    scan_id: str,
    request: Request,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> ScanAnalysisResponse:
    scan, case = _load_scan_and_case_or_404(db, scan_id)
    _assert_scan_read_or_trigger_access(db, case, auth)

    job_queue: XrayJobQueue = request.app.state.xray_job_queue
    recover_stale_xray_jobs(
        db, settings, queue=job_queue, session_factory=request.app.state.db_session_factory
    )

    # Idempotency guard: return existing queued/running job if already active
    active = db.scalar(
        select(ScanAnalysis)
        .where(
            ScanAnalysis.scan_id == scan.id,
            ScanAnalysis.status.in_(["queued", "running"]),
        )
        .order_by(ScanAnalysis.created_at.desc())
    )
    if active is not None:
        return _serialize_analysis(active)

    bundle, unavailable_reason = load_xray_model_bundle(settings)
    if bundle is None:
        analysis = ScanAnalysis(
            scan_id=scan.id,
            case_id=case.id,
            requested_by_id=auth.user.id,
            status="unavailable",
            localization_status="unavailable",
            timeout_seconds=settings.xray_inference_timeout_seconds,
            error_message=unavailable_reason or "Experimental X-ray model is unavailable.",
            limitations_json=json.dumps(
                [
                    "Experimental X-ray model artifact is unavailable; no prediction generated.",
                    "Fracture localization is unavailable without clinician-reviewed boxes/masks.",
                ]
            ),
            completed_at=datetime.now(UTC),
        )
        scan.analysis_status = "unavailable"
        db.add(analysis)
        db.flush()
        db.add(
            AuditEvent(
                actor_user_id=auth.user.id,
                action="scan.analysis_unavailable",
                resource_type="scan_analysis",
                resource_id=analysis.id,
            )
        )
        db.commit()
        db.refresh(analysis)
        return _serialize_analysis(analysis)

    if job_queue.active_or_queued_count(db) >= settings.xray_max_queued_jobs:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Analysis job queue is currently full. Please retry shortly.",
        )

    analysis = ScanAnalysis(
        scan_id=scan.id,
        case_id=case.id,
        requested_by_id=auth.user.id,
        status="queued",
        task_name=bundle.task_name,
        model_id=bundle.model_id,
        model_version=bundle.model_version,
        preprocessing_version=bundle.preprocessing_version,
        localization_status="unavailable",
        timeout_seconds=settings.xray_inference_timeout_seconds,
        limitations_json=json.dumps(list(bundle.limitations)),
    )
    scan.analysis_status = "queued"
    db.add(analysis)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action="scan.analysis_queued",
            resource_type="scan_analysis",
            resource_id=analysis.id,
        )
    )
    db.commit()
    db.refresh(analysis)

    job_queue.submit_analysis(
        analysis_id=analysis.id,
        session_factory=request.app.state.db_session_factory,
        settings=settings,
    )
    return _serialize_analysis(analysis)


@router.get(
    "/scans/{scan_id}/analyses",
    response_model=list[ScanAnalysisResponse],
    summary="List experimental analysis jobs and results for a scan",
)
def list_scan_analyses(
    scan_id: str,
    request: Request,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> list[ScanAnalysisResponse]:
    scan, case = _load_scan_and_case_or_404(db, scan_id)
    _assert_scan_read_or_trigger_access(db, case, auth)
    recover_stale_xray_jobs(
        db,
        settings,
        queue=request.app.state.xray_job_queue,
        session_factory=request.app.state.db_session_factory,
    )

    records = db.scalars(
        select(ScanAnalysis)
        .where(ScanAnalysis.scan_id == scan.id)
        .order_by(ScanAnalysis.created_at.desc())
    ).all()
    return [_serialize_analysis(item) for item in records]


@router.patch(
    "/analyses/{analysis_id}/review",
    response_model=ScanAnalysisResponse,
    summary="Assigned clinician confirms, corrects, or rejects an experimental finding",
)
def review_scan_analysis(
    analysis_id: str,
    payload: ReviewAnalysisRequest,
    auth: AuthContext = Depends(require_roles("clinician")),
    db: Session = Depends(get_db),
) -> ScanAnalysisResponse:
    analysis = db.get(ScanAnalysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Analysis not found.")

    if not _is_clinician_assigned(db, analysis.case_id, auth.user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not assigned as a clinician on this wrist case.",
        )

    if analysis.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot review an analysis in status '{analysis.status}'.",
        )

    if payload.review_status == "corrected" and not payload.clinician_override_label:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide clinician_override_label when marking an analysis as corrected.",
        )

    analysis.review_status = payload.review_status
    analysis.clinician_override_label = payload.clinician_override_label
    analysis.clinician_review_notes = payload.clinician_review_notes
    analysis.reviewed_by_id = auth.user.id
    analysis.reviewed_at = datetime.now(UTC)

    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action=f"scan.analysis_review_{payload.review_status}",
            resource_type="scan_analysis",
            resource_id=analysis.id,
        )
    )
    db.commit()
    db.refresh(analysis)
    return _serialize_analysis(analysis)


@router.get(
    "/scans/{scan_id}/annotations",
    response_model=list[ClinicianAnnotationResponse],
    summary="List clinician-entered annotations for a scan",
)
def list_scan_annotations(
    scan_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[ClinicianAnnotationResponse]:
    scan, case = _load_scan_and_case_or_404(db, scan_id)
    _assert_scan_read_or_trigger_access(db, case, auth)

    items = db.scalars(
        select(ClinicianAnnotation)
        .where(ClinicianAnnotation.scan_id == scan.id)
        .order_by(ClinicianAnnotation.created_at.desc())
    ).all()
    return [ClinicianAnnotationResponse.model_validate(item) for item in items]


@router.post(
    "/scans/{scan_id}/annotations",
    response_model=ClinicianAnnotationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Assigned clinician records a clinician-entered fracture annotation",
)
def create_scan_annotation(
    scan_id: str,
    payload: ClinicianAnnotationCreateRequest,
    auth: AuthContext = Depends(require_roles("clinician")),
    db: Session = Depends(get_db),
) -> ClinicianAnnotationResponse:
    scan, case = _load_scan_and_case_or_404(db, scan_id)
    if not _is_clinician_assigned(db, case.id, auth.user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not assigned as a clinician on this wrist case.",
        )

    if payload.bbox_x_max is not None and payload.bbox_y_max is not None:
        if payload.bbox_x_max > scan.width_px or payload.bbox_y_max > scan.height_px:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Bounding box exceeds scan pixel dimensions "
                    f"({scan.width_px}x{scan.height_px})."
                ),
            )
        if payload.fracture_status == "no_fracture":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Annotations with fracture_status='no_fracture' cannot include a box.",
            )

    annotation = ClinicianAnnotation(
        scan_id=scan.id,
        case_id=case.id,
        reviewer_id=auth.user.id,
        reviewer_name=auth.user.full_name,
        reviewer_role="clinician",
        annotation_source="clinician_entered",
        coordinate_convention="top_left_pixel_xy",
        image_width_px=scan.width_px,
        image_height_px=scan.height_px,
        anatomical_region=payload.anatomical_region,
        view_projection=payload.view_projection,
        anatomical_side=payload.anatomical_side,
        fracture_status=payload.fracture_status,
        region_label=payload.region_label,
        bbox_x_min=payload.bbox_x_min,
        bbox_y_min=payload.bbox_y_min,
        bbox_x_max=payload.bbox_x_max,
        bbox_y_max=payload.bbox_y_max,
        notes=payload.notes,
    )
    db.add(annotation)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action="scan.clinician_annotation_create",
            resource_type="clinician_annotation",
            resource_id=annotation.id,
        )
    )
    db.commit()
    db.refresh(annotation)
    return ClinicianAnnotationResponse.model_validate(annotation)
