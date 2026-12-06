from __future__ import annotations

from datetime import UTC, date, datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.timezone import DEFAULT_TIMEZONE, resolve_schedule_date
from app.models.case import AuditEvent, WristCase
from app.models.plan import Exercise, ExercisePlan, PlanExercise
from app.models.user import User
from app.schemas.plan import (
    ExercisePlanResponse,
    PlanCreateOrUpdateRequest,
    PlanExerciseResponse,
    TodayAvailability,
    TodayExercisesResponse,
)

DEFAULT_WRIST_EXERCISES = [
    {
        "slug": "wrist_flexion_extension",
        "name": "Active Wrist Flexion & Extension",
        "anatomical_region": "wrist",
        "description": (
            "Controlled sagittal-plane wrist bending (flexion) and straightening (extension) "
            "performed strictly within clinician-approved comfort and ROM limits."
        ),
        "instructions": (
            "1. Rest your forearm comfortably on a flat surface with the wrist and hand clear of "
            "the edge. 2. Keep fingers relaxed. 3. Slowly bend your wrist downward (flexion) "
            "within your approved limit, then lift upward (extension). 4. Stop immediately if you "
            "feel sharp pain, numbness, or increasing swelling."
        ),
        "camera_positioning": (
            "Side-on profile setup: position the webcam 50-80 cm perpendicular to the forearm "
            "so the elbow/forearm reference, wrist joint, and hand landmarks stay clearly visible "
            "in even lighting."
        ),
        "tracking_support_status": "supported",
        "source": "BCD705 Wrist Rehabilitation Research Catalog (non-prescriptive template)",
        "clinical_review_status": "clinician_reviewed_template",
    },
    {
        "slug": "wrist_radial_ulnar_deviation",
        "name": "Wrist Radial & Ulnar Deviation",
        "anatomical_region": "wrist",
        "description": (
            "Gentle side-to-side motion toward the thumb side (radial) and little-finger side "
            "(ulnar) when explicitly cleared by an assigned clinician."
        ),
        "instructions": (
            "1. Rest your forearm and palm flat on a table. 2. Slowly slide your hand toward the "
            "thumb side, return to neutral, then glide toward the little-finger side without "
            "lifting the forearm."
        ),
        "camera_positioning": (
            "Top-down planar view required; automated landmark tracking is currently unavailable "
            "for radial/ulnar deviation."
        ),
        "tracking_support_status": "unavailable",
        "source": "BCD705 Wrist Rehabilitation Research Catalog (non-prescriptive template)",
        "clinical_review_status": "clinician_reviewed_template",
    },
    {
        "slug": "wrist_pronation_supination",
        "name": "Forearm Pronation & Supination",
        "anatomical_region": "wrist",
        "description": (
            "Controlled forearm rotation turning the palm upward (supination) and downward "
            "(pronation) with the elbow stabilized at 90 degrees."
        ),
        "instructions": (
            "1. Keep your elbow gently against your side bent to 90 degrees. 2. Rotate slowly "
            "palm-up, pause briefly, and rotate palm-down only within clinician limits."
        ),
        "camera_positioning": (
            "Front/axial camera angle required; automated landmark tracking is currently "
            "unavailable for pronation/supination."
        ),
        "tracking_support_status": "unavailable",
        "source": "BCD705 Wrist Rehabilitation Research Catalog (non-prescriptive template)",
        "clinical_review_status": "clinician_reviewed_template",
    },
    {
        "slug": "tendon_gliding_gentle",
        "name": "Gentle Finger & Tendon Gliding",
        "anatomical_region": "wrist",
        "description": (
            "Low-load finger tendon gliding sequence maintaining finger mobility while keeping "
            "the wrist supported per clinician instructions."
        ),
        "instructions": (
            "1. Support the wrist in neutral as instructed by your clinician. 2. Move slowly "
            "through straight fingers, tabletop, hook fist, and full fist within comfortable "
            "limits."
        ),
        "camera_positioning": (
            "Automated repetition counting is unavailable for multi-joint tendon gliding."
        ),
        "tracking_support_status": "unavailable",
        "source": "BCD705 Wrist Rehabilitation Research Catalog (non-prescriptive template)",
        "clinical_review_status": "clinician_reviewed_template",
    },
]

VALID_PLAN_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"approved"},
    "approved": {"active", "superseded"},
    "active": {"paused", "completed", "superseded"},
    "paused": {"active", "completed", "superseded"},
    "completed": set(),
    "superseded": set(),
}


def ensure_exercise_catalog(db: Session) -> list[Exercise]:
    """Ensure the baseline wrist exercise catalog exists in the database."""
    existing = {ex.slug: ex for ex in db.scalars(select(Exercise)).all()}
    created = False
    for item in DEFAULT_WRIST_EXERCISES:
        if item["slug"] not in existing:
            ex = Exercise(**item)
            db.add(ex)
            created = True
    if created:
        db.commit()
    return list(db.scalars(select(Exercise).order_by(Exercise.name.asc())).all())


def load_plan_or_404(db: Session, plan_id: str) -> ExercisePlan:
    plan = db.scalar(
        select(ExercisePlan)
        .options(selectinload(ExercisePlan.items).selectinload(PlanExercise.exercise))
        .where(ExercisePlan.id == plan_id)
    )
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Exercise plan not found."
        )
    return plan


def serialize_plan(db: Session, plan: ExercisePlan) -> ExercisePlanResponse:
    clinician_name: str | None = None
    if plan.clinician_id:
        clinician = db.get(User, plan.clinician_id)
        clinician_name = clinician.full_name if clinician else None

    exercises = [
        PlanExerciseResponse(
            id=item.id,
            exercise_id=item.exercise_id,
            exercise_slug=item.exercise.slug,
            exercise_name=item.exercise.name,
            tracking_support_status=item.exercise.tracking_support_status,  # type: ignore[arg-type]
            instructions=item.exercise.instructions,
            camera_positioning=item.exercise.camera_positioning,
            sort_order=item.sort_order,
            sets=item.sets,
            reps_per_set=item.reps_per_set,
            hold_seconds=item.hold_seconds,
            frequency_per_day=item.frequency_per_day,
            target_rom_deg=item.target_rom_deg,
            clinician_notes=item.clinician_notes,
        )
        for item in sorted(plan.items, key=lambda x: x.sort_order)
    ]

    return ExercisePlanResponse(
        id=plan.id,
        case_id=plan.case_id,
        version_number=plan.version_number,
        status=plan.status,  # type: ignore[arg-type]
        created_by_id=plan.created_by_id,
        clinician_id=plan.clinician_id,
        clinician_name=clinician_name,
        approved_by_id=plan.approved_by_id,
        approved_at=plan.approved_at,
        activated_at=plan.activated_at,
        effective_start_date=plan.effective_start_date,
        effective_end_date=plan.effective_end_date,
        review_date=plan.review_date,
        schedule_timezone=plan.schedule_timezone,
        permitted_rom_min_deg=plan.permitted_rom_min_deg,
        permitted_rom_max_deg=plan.permitted_rom_max_deg,
        restrictions=plan.restrictions,
        stop_instructions=plan.stop_instructions,
        clinical_notes=plan.clinical_notes,
        status_reason=plan.status_reason,
        flag_pain_threshold=plan.flag_pain_threshold,
        flag_completeness_min=plan.flag_completeness_min,
        flag_rom_drop_deg=plan.flag_rom_drop_deg,
        supersedes_plan_id=plan.supersedes_plan_id,
        exercises=exercises,
        created_at=plan.created_at,
        updated_at=plan.updated_at,
    )


def _next_plan_version(db: Session, case_id: str) -> int:
    max_ver = db.scalar(
        select(func.max(ExercisePlan.version_number)).where(ExercisePlan.case_id == case_id)
    )
    return int(max_ver or 0) + 1


def _validate_and_build_items(
    db: Session, payload: PlanCreateOrUpdateRequest
) -> list[PlanExercise]:
    ensure_exercise_catalog(db)
    exercise_ids = [item.exercise_id for item in payload.exercises]
    found = {
        ex.id: ex
        for ex in db.scalars(select(Exercise).where(Exercise.id.in_(exercise_ids))).all()
    }
    if len(found) != len(set(exercise_ids)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="One or more exercise_id values do not exist in the catalog.",
        )

    items: list[PlanExercise] = []
    for idx, ex_in in enumerate(payload.exercises):
        if ex_in.target_rom_deg is not None:
            if (
                payload.permitted_rom_min_deg is not None
                and ex_in.target_rom_deg < payload.permitted_rom_min_deg
            ) or (
                payload.permitted_rom_max_deg is not None
                and ex_in.target_rom_deg > payload.permitted_rom_max_deg
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="target_rom_deg must stay within permitted_rom_min_deg and max_deg.",
                )
        items.append(
            PlanExercise(
                exercise_id=ex_in.exercise_id,
                sort_order=idx,
                sets=ex_in.sets,
                reps_per_set=ex_in.reps_per_set,
                hold_seconds=ex_in.hold_seconds,
                frequency_per_day=ex_in.frequency_per_day,
                target_rom_deg=ex_in.target_rom_deg,
                clinician_notes=ex_in.clinician_notes,
            )
        )
    return items


def create_draft_plan(
    db: Session,
    case: WristCase,
    actor: User,
    payload: PlanCreateOrUpdateRequest,
) -> ExercisePlan:
    items = _validate_and_build_items(db, payload)
    current_active = db.scalar(
        select(ExercisePlan)
        .where(
            ExercisePlan.case_id == case.id,
            ExercisePlan.status.in_(["active", "paused", "approved"]),
        )
        .order_by(ExercisePlan.version_number.desc())
    )

    patient = db.get(User, case.patient_id)
    schedule_timezone = payload.schedule_timezone or (
        patient.timezone if patient else DEFAULT_TIMEZONE
    )
    plan = ExercisePlan(
        case_id=case.id,
        version_number=_next_plan_version(db, case.id),
        status="draft",
        created_by_id=actor.id,
        clinician_id=actor.id if actor.role == "clinician" else None,
        effective_start_date=payload.effective_start_date,
        effective_end_date=payload.effective_end_date,
        review_date=payload.review_date,
        schedule_timezone=schedule_timezone,
        permitted_rom_min_deg=payload.permitted_rom_min_deg,
        permitted_rom_max_deg=payload.permitted_rom_max_deg,
        restrictions=payload.restrictions,
        stop_instructions=payload.stop_instructions,
        clinical_notes=payload.clinical_notes,
        flag_pain_threshold=payload.flag_pain_threshold,
        flag_completeness_min=payload.flag_completeness_min,
        flag_rom_drop_deg=payload.flag_rom_drop_deg,
        supersedes_plan_id=current_active.id if current_active else None,
        items=items,
    )
    db.add(plan)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action="plan.create_draft",
            resource_type="exercise_plan",
            resource_id=plan.id,
        )
    )
    db.commit()
    db.expire_all()
    return load_plan_or_404(db, plan.id)


def prepare_template_draft_plan(db: Session, case: WristCase, actor: User) -> ExercisePlan:
    """Prepare a non-active draft from the reviewed wrist flexion/extension template.

    Never prescribes universal safe dosage or ROM limits and cannot be activated
    without clinician completion and explicit approval.
    """
    catalog = ensure_exercise_catalog(db)
    flex_ext = next((e for e in catalog if e.slug == "wrist_flexion_extension"), catalog[0])
    patient = db.get(User, case.patient_id)
    plan = ExercisePlan(
        case_id=case.id,
        version_number=_next_plan_version(db, case.id),
        status="draft",
        created_by_id=actor.id,
        clinician_id=None,
        schedule_timezone=patient.timezone if patient else DEFAULT_TIMEZONE,
        restrictions=case.restrictions,
        stop_instructions=None,
        clinical_notes=(
            "Prepared draft template awaiting clinician prescription of sets, reps, "
            "permitted ROM, effective dates, and stop instructions."
        ),
        items=[
            PlanExercise(
                exercise_id=flex_ext.id,
                sort_order=0,
                sets=1,
                reps_per_set=1,
                hold_seconds=0,
                frequency_per_day=1,
                target_rom_deg=None,
                clinician_notes="Placeholder template — clinician must set dosage before approval.",
            )
        ],
    )
    db.add(plan)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action="plan.prepare_template_draft",
            resource_type="exercise_plan",
            resource_id=plan.id,
        )
    )
    db.commit()
    db.expire_all()
    return load_plan_or_404(db, plan.id)


def update_draft_plan(
    db: Session,
    plan: ExercisePlan,
    actor: User,
    payload: PlanCreateOrUpdateRequest,
) -> ExercisePlan:
    if plan.status != "draft":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Only draft plans can be edited in place (current status: '{plan.status}'). "
                "Create a new plan version instead."
            ),
        )

    new_items = _validate_and_build_items(db, payload)
    plan.items.clear()
    db.flush()
    plan.items.extend(new_items)

    plan.clinician_id = actor.id
    plan.effective_start_date = payload.effective_start_date
    plan.effective_end_date = payload.effective_end_date
    plan.review_date = payload.review_date
    if payload.schedule_timezone is not None:
        plan.schedule_timezone = payload.schedule_timezone
    plan.permitted_rom_min_deg = payload.permitted_rom_min_deg
    plan.permitted_rom_max_deg = payload.permitted_rom_max_deg
    plan.restrictions = payload.restrictions
    plan.stop_instructions = payload.stop_instructions
    plan.clinical_notes = payload.clinical_notes
    plan.flag_pain_threshold = payload.flag_pain_threshold
    plan.flag_completeness_min = payload.flag_completeness_min
    plan.flag_rom_drop_deg = payload.flag_rom_drop_deg
    plan.updated_at = datetime.now(UTC)

    db.add(
        AuditEvent(
            actor_user_id=actor.id,
            action="plan.update_draft",
            resource_type="exercise_plan",
            resource_id=plan.id,
        )
    )
    db.commit()
    db.expire_all()
    return load_plan_or_404(db, plan.id)


def _assert_transition(plan: ExercisePlan, target_status: str) -> None:
    allowed = VALID_PLAN_TRANSITIONS.get(plan.status, set())
    if target_status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invalid plan transition from '{plan.status}' to '{target_status}'.",
        )


def approve_plan(
    db: Session,
    plan: ExercisePlan,
    clinician: User,
    activate_immediately: bool = False,
) -> ExercisePlan:
    _assert_transition(plan, "approved")
    if not plan.items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Plan must contain at least one exercise before approval.",
        )
    if plan.effective_start_date is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="effective_start_date is required before clinician approval.",
        )
    if not plan.stop_instructions:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Patient-specific stop_instructions are required before clinician approval.",
        )
    if not plan.restrictions:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Permitted ROM / restrictions must be documented before clinician approval.",
        )

    now = datetime.now(UTC)
    plan.status = "approved"
    plan.clinician_id = clinician.id
    plan.approved_by_id = clinician.id
    plan.approved_at = now
    plan.updated_at = now

    db.add(
        AuditEvent(
            actor_user_id=clinician.id,
            action="plan.approve",
            resource_type="exercise_plan",
            resource_id=plan.id,
        )
    )

    if activate_immediately:
        _activate_plan_internal(db, plan, clinician, now)

    db.commit()
    db.expire_all()
    return load_plan_or_404(db, plan.id)


def _activate_plan_internal(
    db: Session,
    plan: ExercisePlan,
    clinician: User,
    now: datetime,
) -> None:
    _assert_transition(plan, "active")
    prior_plans = db.scalars(
        select(ExercisePlan).where(
            ExercisePlan.case_id == plan.case_id,
            ExercisePlan.id != plan.id,
            ExercisePlan.status.in_(["active", "paused", "approved"]),
        )
    ).all()
    for prior in prior_plans:
        prior.status = "superseded"
        prior.status_reason = f"Superseded by version {plan.version_number}."
        prior.updated_at = now
        if plan.supersedes_plan_id is None:
            plan.supersedes_plan_id = prior.id

    plan.status = "active"
    plan.activated_at = now
    plan.updated_at = now
    db.add(
        AuditEvent(
            actor_user_id=clinician.id,
            action="plan.activate",
            resource_type="exercise_plan",
            resource_id=plan.id,
        )
    )


def transition_plan_status(
    db: Session,
    plan: ExercisePlan,
    clinician: User,
    target_status: str,
    reason: str | None = None,
) -> ExercisePlan:
    now = datetime.now(UTC)
    if target_status == "active" and plan.status == "approved":
        _activate_plan_internal(db, plan, clinician, now)
    else:
        _assert_transition(plan, target_status)
        plan.status = target_status
        if reason is not None:
            plan.status_reason = reason
        plan.updated_at = now
        db.add(
            AuditEvent(
                actor_user_id=clinician.id,
                action=f"plan.{target_status}",
                resource_type="exercise_plan",
                resource_id=plan.id,
            )
        )

    db.commit()
    db.expire_all()
    return load_plan_or_404(db, plan.id)


def build_today_exercises(
    db: Session,
    case: WristCase,
    as_of_date: date | None = None,
    now_utc: datetime | None = None,
) -> TodayExercisesResponse:
    plans = db.scalars(
        select(ExercisePlan)
        .options(selectinload(ExercisePlan.items).selectinload(PlanExercise.exercise))
        .where(ExercisePlan.case_id == case.id)
        .order_by(ExercisePlan.version_number.desc())
    ).all()

    active_plan = next((p for p in plans if p.status == "active"), None)
    paused_plan = next((p for p in plans if p.status == "paused"), None)
    approved_plan = next((p for p in plans if p.status == "approved"), None)
    draft_plan = next((p for p in plans if p.status == "draft"), None)

    selected_for_tz = active_plan or paused_plan or approved_plan or draft_plan
    patient = db.get(User, case.patient_id)
    schedule_timezone = (
        selected_for_tz.schedule_timezone
        if selected_for_tz is not None
        else (patient.timezone if patient else DEFAULT_TIMEZONE)
    )
    today = as_of_date or resolve_schedule_date(schedule_timezone, now_utc=now_utc)

    selected: ExercisePlan | None = None
    availability: TodayAvailability = "no_active_plan"
    message = "No exercise plan has been approved for this case yet."
    exercises: list[PlanExerciseResponse] = []

    if active_plan is not None:
        selected = active_plan
        if active_plan.effective_start_date and today < active_plan.effective_start_date:
            availability = "scheduled"
            message = (
                f"Approved plan v{active_plan.version_number} starts on "
                f"{active_plan.effective_start_date}."
            )
        elif active_plan.effective_end_date and today > active_plan.effective_end_date:
            availability = "expired"
            message = (
                f"Plan v{active_plan.version_number} expired on {active_plan.effective_end_date}. "
                "Clinician review and renewal are required before resuming exercises."
            )
        else:
            availability = "active"
            message = f"Active clinician-approved plan v{active_plan.version_number}."
            serialized = serialize_plan(db, active_plan)
            exercises = serialized.exercises
            return TodayExercisesResponse(
                case_id=case.id,
                case_title=case.title,
                affected_side=case.affected_side,
                as_of_date=today,
                schedule_timezone=schedule_timezone,
                availability=availability,
                message=message,
                plan=serialized,
                exercises=exercises,
            )
    elif paused_plan is not None:
        selected = paused_plan
        availability = "paused"
        reason_suffix = f" Reason: {paused_plan.status_reason}" if paused_plan.status_reason else ""
        message = (
            f"Plan v{paused_plan.version_number} is currently paused by your clinician."
            f"{reason_suffix}"
        )
    elif approved_plan is not None:
        selected = approved_plan
        availability = "awaiting_activation"
        message = (
            f"Plan v{approved_plan.version_number} is approved and awaiting clinician activation."
        )
    elif draft_plan is not None:
        selected = draft_plan
        availability = "awaiting_approval"
        message = (
            f"Draft plan v{draft_plan.version_number} is awaiting assigned clinician review "
            "and approval."
        )

    return TodayExercisesResponse(
        case_id=case.id,
        case_title=case.title,
        affected_side=case.affected_side,
        as_of_date=today,
        schedule_timezone=schedule_timezone,
        availability=availability,
        message=message,
        plan=serialize_plan(db, selected) if selected is not None else None,
        exercises=exercises,
    )
