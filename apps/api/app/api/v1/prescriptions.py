import json
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, get_db, get_settings_dep
from app.api.v1.auth import _create_user_session, _set_auth_cookies
from app.api.v1.cases import _assert_case_read_access, _load_case_or_404
from app.core.config import Settings
from app.core.security import hash_password
from app.core.timezone import resolve_schedule_date
from app.models.case import AuditEvent, WristCase
from app.models.plan import ExercisePlan, RehabilitationPrescription
from app.models.user import User
from app.schemas.plan import (
    DemoStartResponse,
    PrescribedExerciseEntryInput,
    PrescriptionResponse,
    PrescriptionReviewRequest,
    PrescriptionWithPlanResponse,
)
from app.services.plans import ensure_exercise_catalog, serialize_plan
from app.services.prescriptions import (
    CATALOG_MAPPING_VERSION,
    create_manual_or_reviewed_prescription,
    evaluate_prescription_readiness,
    extract_prescription_fields_from_pages,
    serialize_prescription,
)
from app.services.storage import (
    ScanStorageError,
    read_upload_bounded,
    resolve_safe_storage_path,
    validate_and_store_prescription_document,
)

router = APIRouter(tags=["prescriptions"])

DEMO_EMAIL = "demo.sample@rehab.local"


def _load_prescription_or_404(db: Session, prescription_id: str) -> RehabilitationPrescription:
    rx = db.get(RehabilitationPrescription, prescription_id)
    if rx is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prescription record not found.",
        )
    return rx


@router.get(
    "/cases/{case_id}/prescriptions",
    response_model=list[PrescriptionResponse],
    summary="List recorded doctor prescriptions / instructions for a wrist case",
)
def list_case_prescriptions(
    case_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[PrescriptionResponse]:
    case = _load_case_or_404(db, case_id)
    _assert_case_read_access(db, case, auth.user)

    records = db.scalars(
        select(RehabilitationPrescription)
        .where(RehabilitationPrescription.case_id == case.id)
        .order_by(RehabilitationPrescription.created_at.desc())
    ).all()
    return [serialize_prescription(db, rx) for rx in records]


@router.post(
    "/cases/{case_id}/prescriptions/upload",
    response_model=PrescriptionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a prescription or report document for private storage and review",
)
async def upload_case_prescription(
    case_id: str,
    file: UploadFile = File(...),
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> PrescriptionResponse:
    case = _load_case_or_404(db, case_id)
    if case.patient_id != auth.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owning patient may upload prescription instructions for this case.",
        )

    try:
        raw_bytes = await read_upload_bounded(file, settings.max_scan_upload_bytes)
        stored = validate_and_store_prescription_document(raw_bytes, file.filename, settings)
    except ScanStorageError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    catalog = ensure_exercise_catalog(db)
    catalog_by_slug = {ex.slug: ex for ex in catalog}

    extracted = extract_prescription_fields_from_pages(stored.extracted_pages, catalog_by_slug)
    extraction_status = (
        "extracted_text" if stored.extracted_pages else "manual_transcription_required"
    )
    notes_items = []
    if stored.extraction_note:
        notes_items.append(stored.extraction_note)
    notes_items.extend(extracted.get("notes") or [])

    from datetime import date as date_cls

    def parse_iso_date(val: str | None):
        return date_cls.fromisoformat(val) if val else None

    rx_date = parse_iso_date(extracted.get("prescription_date"))
    s_date = parse_iso_date(extracted.get("start_date"))
    e_date = parse_iso_date(extracted.get("end_date"))
    r_date = parse_iso_date(extracted.get("review_date"))

    reasons = evaluate_prescription_readiness(
        case,
        document_classification=extracted["document_classification"],
        prescribing_professional=extracted["prescribing_professional"],
        prescription_date=rx_date,
        prescribed_side=extracted["prescribed_side"],
        clearance_status=extracted["clearance_status"],
        start_date=s_date,
        end_date=e_date,
        review_date=r_date,
        start_condition=extracted["start_condition"],
        immobilization_status=extracted["immobilization_status"],
        permitted_rom_min_deg=extracted["permitted_rom_min_deg"],
        permitted_rom_max_deg=extracted["permitted_rom_max_deg"],
        restrictions=extracted["restrictions"],
        stop_instructions=extracted["stop_instructions"],
        exercises=extracted["exercises"],
    )

    rx = RehabilitationPrescription(
        id=stored.prescription_id,
        case_id=case.id,
        uploaded_by_id=auth.user.id,
        source_kind="uploaded_document",
        source_verification_status="synthetic_demo"
        if auth.user.is_demo_account
        else "patient_reported",
        original_filename=stored.display_filename,
        document_rel_path=stored.document_rel_path,
        mime_type=stored.mime_type,
        file_size_bytes=stored.file_size_bytes,
        sha256_hex=stored.sha256_hex,
        extraction_status=extraction_status,
        document_classification=extracted["document_classification"],
        raw_extracted_text=extracted["raw_extracted_text"],
        original_extracted_json=json.dumps(extracted),
        source_references_json=json.dumps(extracted["source_references"]),
        extraction_notes=" ".join(notes_items) if notes_items else None,
        prescribing_professional=extracted["prescribing_professional"],
        prescription_date=rx_date,
        prescribed_side=extracted["prescribed_side"],
        clearance_status=extracted["clearance_status"],
        start_date=s_date,
        end_date=e_date,
        review_date=r_date,
        start_condition=extracted["start_condition"],
        immobilization_status=extracted["immobilization_status"],
        permitted_rom_min_deg=extracted["permitted_rom_min_deg"],
        permitted_rom_max_deg=extracted["permitted_rom_max_deg"],
        restrictions=extracted["restrictions"],
        stop_instructions=extracted["stop_instructions"],
        prescribed_exercises_json=json.dumps(extracted["exercises"]),
        clarification_needed_reasons_json=json.dumps(reasons),
        catalog_mapping_version=CATALOG_MAPPING_VERSION,
        is_demo_sample=bool(auth.user.is_demo_account),
    )
    db.add(rx)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action="prescription.upload",
            resource_type="rehabilitation_prescription",
            resource_id=rx.id,
        )
    )
    db.commit()
    db.refresh(rx)
    return serialize_prescription(db, rx)


@router.post(
    "/cases/{case_id}/prescriptions",
    response_model=PrescriptionWithPlanResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Patient records manual doctor prescription instructions and organizes schedule",
)
def create_manual_prescription(
    case_id: str,
    payload: PrescriptionReviewRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> PrescriptionWithPlanResponse:
    case = _load_case_or_404(db, case_id)
    if case.patient_id != auth.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owning patient may record rehabilitation instructions for this case.",
        )

    rx, plan = create_manual_or_reviewed_prescription(
        db, case, auth.user, payload, is_demo_sample=bool(auth.user.is_demo_account)
    )
    return PrescriptionWithPlanResponse(
        prescription=serialize_prescription(db, rx),
        plan=serialize_plan(db, plan) if plan else None,
    )


@router.patch(
    "/prescriptions/{prescription_id}/review",
    response_model=PrescriptionWithPlanResponse,
    summary="Patient reviews/edits extracted prescription fields and prepares plan schedule",
)
def review_uploaded_prescription(
    prescription_id: str,
    payload: PrescriptionReviewRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> PrescriptionWithPlanResponse:
    rx = _load_prescription_or_404(db, prescription_id)
    case = _load_case_or_404(db, rx.case_id)
    if case.patient_id != auth.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owning patient may review and confirm extracted instructions.",
        )

    updated_rx, plan = create_manual_or_reviewed_prescription(
        db,
        case,
        auth.user,
        payload,
        existing_rx=rx,
        is_demo_sample=bool(rx.is_demo_sample),
    )
    return PrescriptionWithPlanResponse(
        prescription=serialize_prescription(db, updated_rx),
        plan=serialize_plan(db, plan) if plan else None,
    )


@router.get(
    "/prescriptions/{prescription_id}/document",
    summary="Authenticated private download of a prescription document",
)
def download_prescription_document(
    prescription_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> FileResponse:
    rx = _load_prescription_or_404(db, prescription_id)
    case = _load_case_or_404(db, rx.case_id)
    _assert_case_read_access(db, case, auth.user)

    if not rx.document_rel_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This prescription entry has no attached document file.",
        )

    try:
        file_path = resolve_safe_storage_path(settings.storage_root, rx.document_rel_path)
    except ScanStorageError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    if not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored prescription file is missing from private storage.",
        )

    return FileResponse(
        path=file_path,
        media_type=rx.mime_type or "application/octet-stream",
        filename=rx.original_filename or "prescription",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/cases/{case_id}/prescriptions/demo-sample",
    response_model=PrescriptionWithPlanResponse,
    summary="Guardrail endpoint blocking sample prescriptions on real patient cases",
)
def reject_demo_sample_on_real_case(
    case_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> PrescriptionWithPlanResponse:
    case = _load_case_or_404(db, case_id)
    if case.patient_id != auth.user.id or not auth.user.is_demo_account:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Sample prescriptions are restricted to isolated demo accounts and never "
                "activated on real patient cases."
            ),
        )
    catalog = ensure_exercise_catalog(db)
    flex_ex = next((e for e in catalog if e.slug == "wrist_flexion_extension"), catalog[0])
    today = resolve_schedule_date(auth.user.timezone or "UTC")
    payload = PrescriptionReviewRequest(
        prescribing_professional="Dr. Sample Rehab Template (Non-Clinical Demo)",
        prescription_date=today,
        prescribed_side="right",
        clearance_status="cleared_to_start",
        start_date=today,
        end_date=today + timedelta(days=30),
        review_date=today + timedelta(days=14),
        permitted_rom_min_deg=-40.0,
        permitted_rom_max_deg=40.0,
        restrictions="Synthetic demo boundaries (+/-40 deg). Not real medical advice.",
        stop_instructions=(
            "Demo stop instruction: stop immediately if discomfort or fatigue occurs."
        ),
        exercises=[
            PrescribedExerciseEntryInput(
                raw_name="Active Wrist Flexion & Extension",
                catalog_exercise_id=flex_ex.id,
                sets=1,
                reps_per_set=5,
                hold_seconds=0,
                frequency_per_day=1,
                target_rom_deg=35.0,
            )
        ],
    )
    rx, plan = create_manual_or_reviewed_prescription(
        db, case, auth.user, payload, is_demo_sample=True
    )
    return PrescriptionWithPlanResponse(
        prescription=serialize_prescription(db, rx),
        plan=serialize_plan(db, plan) if plan else None,
    )


@router.post(
    "/demo/start",
    response_model=DemoStartResponse,
    summary="Start an isolated non-clinical sample prescription demonstration",
)
def start_isolated_demo(
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> DemoStartResponse:
    demo_user = db.scalar(select(User).where(User.email == DEMO_EMAIL))
    if demo_user is None:
        demo_user = User(
            email=DEMO_EMAIL,
            full_name="Demo Patient (Synthetic Sample)",
            password_hash=hash_password(secrets.token_urlsafe(24)),
            role="patient",
            timezone="UTC",
            is_demo_account=True,
            is_active=True,
        )
        db.add(demo_user)
        db.flush()
    elif not demo_user.is_demo_account:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Demo identifier conflicts with a non-demo user.",
        )

    demo_case = db.scalar(
        select(WristCase)
        .where(WristCase.patient_id == demo_user.id)
        .order_by(WristCase.created_at.asc())
    )
    if demo_case is None:
        demo_case = WristCase(
            patient_id=demo_user.id,
            title="Sample Right Wrist Case (Non-Clinical Demo)",
            affected_side="right",
            patient_reported_context="Isolated synthetic demonstration workspace only.",
        )
        db.add(demo_case)
        db.flush()

    existing_rx = db.scalar(
        select(RehabilitationPrescription)
        .where(
            RehabilitationPrescription.case_id == demo_case.id,
            RehabilitationPrescription.is_demo_sample.is_(True),
        )
        .order_by(RehabilitationPrescription.created_at.desc())
    )
    existing_plan = db.scalar(
        select(ExercisePlan)
        .where(
            ExercisePlan.case_id == demo_case.id,
            ExercisePlan.plan_source == "demo_prescription",
            ExercisePlan.status == "ready_from_prescription",
        )
        .order_by(ExercisePlan.version_number.desc())
    )

    if existing_rx is None or existing_plan is None:
        catalog = ensure_exercise_catalog(db)
        flex_ex = next((e for e in catalog if e.slug == "wrist_flexion_extension"), catalog[0])
        today = resolve_schedule_date(demo_user.timezone or "UTC")
        rx, plan = create_manual_or_reviewed_prescription(
            db,
            demo_case,
            demo_user,
            PrescriptionReviewRequest(
                prescribing_professional="Dr. Sample Rehab Template (Non-Clinical Demo)",
                prescription_date=today,
                prescribed_side="right",
                clearance_status="cleared_to_start",
                start_date=today,
                end_date=today + timedelta(days=30),
                review_date=today + timedelta(days=14),
                permitted_rom_min_deg=-40.0,
                permitted_rom_max_deg=40.0,
                restrictions="Synthetic demo sample (+/-40 deg). Not a medical prescription.",
                stop_instructions="Demo stop rule: stop if discomfort occurs.",
                exercises=[
                    PrescribedExerciseEntryInput(
                        raw_name="Active Wrist Flexion & Extension",
                        catalog_exercise_id=flex_ex.id,
                        sets=1,
                        reps_per_set=5,
                        hold_seconds=0,
                        frequency_per_day=1,
                        target_rom_deg=35.0,
                    )
                ],
            ),
            is_demo_sample=True,
        )
        assert plan is not None
    else:
        rx = existing_rx
        plan = existing_plan

    session, raw_token = _create_user_session(db, demo_user, settings)
    db.add(
        AuditEvent(
            actor_user_id=demo_user.id,
            action="demo.start",
            resource_type="wrist_case",
            resource_id=demo_case.id,
        )
    )
    db.commit()
    db.refresh(session)
    _set_auth_cookies(response, settings, raw_token, session.csrf_token)

    return DemoStartResponse(
        user_id=demo_user.id,
        email=demo_user.email,
        full_name=demo_user.full_name,
        role="patient",
        timezone=demo_user.timezone,
        is_demo_account=True,
        csrf_token=session.csrf_token,
        expires_at=session.expires_at,
        case_id=demo_case.id,
        prescription_id=rx.id,
        plan_id=plan.id,
    )
