from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import AuthContext, get_auth_context, get_db, get_settings_dep, require_roles
from app.core.config import Settings
from app.models.case import AuditEvent, ClinicianAssignment, WristCase, XrayScan
from app.models.user import User
from app.schemas.auth import ClinicianSummary
from app.schemas.case import (
    AssignClinicianRequest,
    CaseResponse,
    ClinicianCaseReviewRequest,
    CreateCaseRequest,
    ScanResponse,
)
from app.services.deletion import delete_case_with_files, delete_scan_with_files
from app.services.storage import (
    ScanStorageError,
    read_upload_bounded,
    resolve_safe_storage_path,
    validate_and_store_scan,
)

router = APIRouter(tags=["cases", "scans"])


def _get_active_assignment(db: Session, case_id: str) -> ClinicianAssignment | None:
    return db.scalar(
        select(ClinicianAssignment).where(
            ClinicianAssignment.case_id == case_id,
            ClinicianAssignment.is_active.is_(True),
        )
    )


def _is_clinician_assigned(db: Session, case_id: str, clinician_id: str) -> bool:
    assignment = db.scalar(
        select(ClinicianAssignment).where(
            ClinicianAssignment.case_id == case_id,
            ClinicianAssignment.clinician_id == clinician_id,
            ClinicianAssignment.is_active.is_(True),
        )
    )
    return assignment is not None


def _serialize_scan(scan: XrayScan, api_v1_prefix: str) -> ScanResponse:
    return ScanResponse(
        id=scan.id,
        case_id=scan.case_id,
        original_filename=scan.original_filename,
        mime_type=scan.mime_type,
        file_size_bytes=scan.file_size_bytes,
        width_px=scan.width_px,
        height_px=scan.height_px,
        captured_date=scan.captured_date,
        notes=scan.notes,
        analysis_status=scan.analysis_status,  # type: ignore[arg-type]
        created_at=scan.created_at,
        derivative_url=f"{api_v1_prefix}/scans/{scan.id}/file?variant=derivative",
        original_url=f"{api_v1_prefix}/scans/{scan.id}/file?variant=original",
    )


def _serialize_case(db: Session, case: WristCase, settings: Settings) -> CaseResponse:
    patient = db.get(User, case.patient_id)
    active_assignment = next((a for a in case.assignments if a.is_active), None)
    assigned_clinician: ClinicianSummary | None = None
    if active_assignment is not None:
        clinician = db.get(User, active_assignment.clinician_id)
        if clinician is not None:
            assigned_clinician = ClinicianSummary.model_validate(clinician)

    sorted_scans = sorted(case.scans, key=lambda s: s.created_at, reverse=True)
    return CaseResponse(
        id=case.id,
        patient_id=case.patient_id,
        patient_name=patient.full_name if patient else "Unknown",
        title=case.title,
        affected_side=case.affected_side,  # type: ignore[arg-type]
        injury_date=case.injury_date,
        patient_reported_context=case.patient_reported_context,
        clinician_confirmed_diagnosis=case.clinician_confirmed_diagnosis,
        treatment_immobilization=case.treatment_immobilization,
        restrictions=case.restrictions,
        diagnosis_confirmed_by_id=case.diagnosis_confirmed_by_id,
        diagnosis_confirmed_at=case.diagnosis_confirmed_at,
        assigned_clinician=assigned_clinician,
        scans=[_serialize_scan(scan, settings.api_v1_prefix) for scan in sorted_scans],
        created_at=case.created_at,
        updated_at=case.updated_at,
    )


def _load_case_or_404(db: Session, case_id: str) -> WristCase:
    case = db.scalar(
        select(WristCase)
        .options(selectinload(WristCase.assignments), selectinload(WristCase.scans))
        .where(WristCase.id == case_id)
    )
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found.")
    return case


def _assert_case_read_access(db: Session, case: WristCase, user: User) -> None:
    if user.role == "patient" and case.patient_id == user.id:
        return
    if user.role == "clinician" and _is_clinician_assigned(db, case.id, user.id):
        return
    if user.role == "admin":
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have access to this wrist case.",
    )


def _validate_clinician_target(db: Session, clinician_id: str) -> User:
    clinician = db.get(User, clinician_id)
    if clinician is None or clinician.role != "clinician" or not clinician.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected clinician account is invalid or inactive.",
        )
    return clinician


@router.get("/cases", response_model=list[CaseResponse], summary="List accessible wrist cases")
def list_cases(
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> list[CaseResponse]:
    base_query = select(WristCase).options(
        selectinload(WristCase.assignments),
        selectinload(WristCase.scans),
    )
    if auth.user.role == "patient":
        stmt = base_query.where(WristCase.patient_id == auth.user.id)
    elif auth.user.role == "clinician":
        stmt = base_query.join(
            ClinicianAssignment,
            ClinicianAssignment.case_id == WristCase.id,
        ).where(
            ClinicianAssignment.clinician_id == auth.user.id,
            ClinicianAssignment.is_active.is_(True),
        )
    else:
        stmt = base_query

    cases = db.scalars(stmt.order_by(WristCase.created_at.desc())).unique().all()
    return [_serialize_case(db, case, settings) for case in cases]


@router.post(
    "/cases",
    response_model=CaseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new patient wrist case",
)
def create_case(
    payload: CreateCaseRequest,
    auth: AuthContext = Depends(require_roles("patient")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> CaseResponse:
    case = WristCase(
        patient_id=auth.user.id,
        title=payload.title,
        affected_side=payload.affected_side,
        injury_date=payload.injury_date,
        patient_reported_context=payload.patient_reported_context,
    )
    db.add(case)
    db.flush()

    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action="case.create",
            resource_type="wrist_case",
            resource_id=case.id,
        )
    )
    db.commit()
    db.expire_all()
    reloaded = _load_case_or_404(db, case.id)
    return _serialize_case(db, reloaded, settings)


@router.get("/cases/{case_id}", response_model=CaseResponse, summary="Get a single wrist case")
def get_case(
    case_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> CaseResponse:
    case = _load_case_or_404(db, case_id)
    _assert_case_read_access(db, case, auth.user)
    return _serialize_case(db, case, settings)


@router.post(
    "/cases/{case_id}/assignment",
    response_model=CaseResponse,
    summary="Administrator assigns or reassigns a clinician to a wrist case",
)
def assign_clinician(
    case_id: str,
    payload: AssignClinicianRequest,
    auth: AuthContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> CaseResponse:
    case = _load_case_or_404(db, case_id)

    clinician = _validate_clinician_target(db, payload.clinician_id)
    now = datetime.now(UTC)
    for existing in case.assignments:
        if existing.is_active:
            existing.is_active = False
            existing.revoked_at = now

    db.add(
        ClinicianAssignment(
            case_id=case.id,
            patient_id=case.patient_id,
            clinician_id=clinician.id,
            assigned_by_id=auth.user.id,
            is_active=True,
        )
    )
    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action="case.assign_clinician",
            resource_type="wrist_case",
            resource_id=case.id,
        )
    )
    db.commit()
    db.expire_all()
    reloaded = _load_case_or_404(db, case.id)
    return _serialize_case(db, reloaded, settings)


@router.patch(
    "/cases/{case_id}/clinician-review",
    response_model=CaseResponse,
    summary="Assigned clinician confirms or corrects case findings and restrictions",
)
def clinician_review_case(
    case_id: str,
    payload: ClinicianCaseReviewRequest,
    auth: AuthContext = Depends(require_roles("clinician")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> CaseResponse:
    case = _load_case_or_404(db, case_id)
    if not _is_clinician_assigned(db, case.id, auth.user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not assigned as a clinician on this wrist case.",
        )

    fields_set = payload.model_fields_set
    if "affected_side" in fields_set and payload.affected_side is not None:
        case.affected_side = payload.affected_side
    if "injury_date" in fields_set:
        case.injury_date = payload.injury_date
    if "clinician_confirmed_diagnosis" in fields_set:
        case.clinician_confirmed_diagnosis = payload.clinician_confirmed_diagnosis
    if "treatment_immobilization" in fields_set:
        case.treatment_immobilization = payload.treatment_immobilization
    if "restrictions" in fields_set:
        case.restrictions = payload.restrictions

    now = datetime.now(UTC)
    case.diagnosis_confirmed_by_id = auth.user.id
    case.diagnosis_confirmed_at = now
    case.updated_at = now

    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action="case.clinician_review",
            resource_type="wrist_case",
            resource_id=case.id,
        )
    )
    db.commit()
    db.expire_all()
    reloaded = _load_case_or_404(db, case.id)
    return _serialize_case(db, reloaded, settings)


@router.post(
    "/cases/{case_id}/scans",
    response_model=ScanResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a private JPEG/PNG X-ray image to a patient case",
)
async def upload_case_scan(
    case_id: str,
    file: UploadFile = File(...),
    captured_date: date | None = Form(default=None),
    notes: str | None = Form(default=None),
    auth: AuthContext = Depends(require_roles("patient")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> ScanResponse:
    case = _load_case_or_404(db, case_id)
    if case.patient_id != auth.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owning patient may upload scans to this case.",
        )

    cleaned_notes = notes.strip()[:2000] if notes and notes.strip() else None

    try:
        raw_bytes = await read_upload_bounded(file, settings.max_scan_upload_bytes)
        stored = validate_and_store_scan(raw_bytes, file.filename, settings)
    except ScanStorageError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    finally:
        await file.close()

    scan = XrayScan(
        id=stored.scan_id,
        case_id=case.id,
        uploaded_by_id=auth.user.id,
        original_filename=stored.display_filename,
        original_rel_path=stored.original_rel_path,
        derivative_rel_path=stored.derivative_rel_path,
        mime_type=stored.mime_type,
        file_size_bytes=stored.file_size_bytes,
        width_px=stored.width_px,
        height_px=stored.height_px,
        sha256_hex=stored.sha256_hex,
        captured_date=captured_date,
        notes=cleaned_notes,
        analysis_status="unavailable",
    )
    db.add(scan)
    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action="scan.upload",
            resource_type="xray_scan",
            resource_id=scan.id,
        )
    )
    db.commit()
    db.refresh(scan)
    return _serialize_scan(scan, settings.api_v1_prefix)


@router.get(
    "/scans/{scan_id}/file",
    summary="Authenticated private retrieval of sanitized scan derivative or original",
)
def download_scan_file(
    scan_id: str,
    variant: Literal["derivative", "original"] = Query(default="derivative"),
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> FileResponse:
    scan = db.get(XrayScan, scan_id)
    if scan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scan not found.")

    case = db.get(WristCase, scan.case_id)
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found.")

    is_owner = auth.user.role == "patient" and case.patient_id == auth.user.id
    is_assigned_clinician = auth.user.role == "clinician" and _is_clinician_assigned(
        db, case.id, auth.user.id
    )
    if not (is_owner or is_assigned_clinician):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view this scan.",
        )

    rel_path = scan.derivative_rel_path if variant == "derivative" else scan.original_rel_path
    try:
        file_path = resolve_safe_storage_path(settings.storage_root, rel_path)
    except ScanStorageError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    if not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored scan file is missing.",
        )

    media_type = "image/png" if variant == "derivative" else scan.mime_type
    disposition = "inline" if variant == "derivative" else "attachment"
    ext = "png" if variant == "derivative" else ("jpg" if scan.mime_type == "image/jpeg" else "png")

    return FileResponse(
        path=file_path,
        media_type=media_type,
        headers={
            "Content-Disposition": f'{disposition}; filename="scan-{scan.id}.{ext}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete(
    "/scans/{scan_id}",
    summary="Owning patient or admin permanently deletes a private scan and stored files",
)
def delete_scan_route(
    scan_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, int | str]:
    scan = db.get(XrayScan, scan_id)
    if scan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scan not found.")
    case = _load_case_or_404(db, scan.case_id)
    is_owner = auth.user.role == "patient" and case.patient_id == auth.user.id
    if not (is_owner or auth.user.role == "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owning patient or an administrator may delete this scan.",
        )
    summary = delete_scan_with_files(db, scan, auth.user, settings)
    return {
        "status": "deleted",
        "scan_id": scan_id,
        "deleted_scans": summary.deleted_scans,
        "removed_files": summary.removed_files,
    }


@router.delete(
    "/cases/{case_id}",
    summary="Owning patient or admin permanently deletes a wrist case and all stored files",
)
def delete_case_route(
    case_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, int | str]:
    case = _load_case_or_404(db, case_id)
    is_owner = auth.user.role == "patient" and case.patient_id == auth.user.id
    if not (is_owner or auth.user.role == "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owning patient or an administrator may delete this wrist case.",
        )
    summary = delete_case_with_files(db, case, auth.user, settings)
    return {
        "status": "deleted",
        "case_id": case_id,
        "deleted_cases": summary.deleted_cases,
        "deleted_scans": summary.deleted_scans,
        "deleted_sessions": summary.deleted_sessions,
        "removed_files": summary.removed_files,
    }
