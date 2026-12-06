from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import AuthContext, get_auth_context, get_db, require_roles
from app.api.v1.cases import _assert_case_read_access, _is_clinician_assigned, _load_case_or_404
from app.models.case import WristCase
from app.models.plan import ExercisePlan, PlanExercise
from app.models.user import User
from app.schemas.plan import (
    ApprovePlanRequest,
    ExerciseCatalogResponse,
    ExercisePlanResponse,
    PlanCreateOrUpdateRequest,
    PlanStatusActionRequest,
    TodayExercisesResponse,
)
from app.services.plans import (
    approve_plan,
    build_today_exercises,
    create_draft_plan,
    ensure_exercise_catalog,
    load_plan_or_404,
    prepare_template_draft_plan,
    serialize_plan,
    transition_plan_status,
    update_draft_plan,
)

router = APIRouter(tags=["exercises", "plans"])


def _assert_assigned_clinician_for_case(db: Session, case_id: str, clinician_id: str) -> None:
    if not _is_clinician_assigned(db, case_id, clinician_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an assigned clinician may create, modify, or approve plans for this case.",
        )


@router.get(
    "/exercises",
    response_model=list[ExerciseCatalogResponse],
    summary="List the wrist rehabilitation exercise catalog",
)
def get_exercise_catalog(
    _auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[ExerciseCatalogResponse]:
    items = ensure_exercise_catalog(db)
    return [ExerciseCatalogResponse.model_validate(item) for item in items]


@router.get(
    "/cases/{case_id}/plans",
    response_model=list[ExercisePlanResponse],
    summary="List versioned exercise plans for a wrist case",
)
def list_case_plans(
    case_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[ExercisePlanResponse]:
    case = _load_case_or_404(db, case_id)
    _assert_case_read_access(db, case, auth.user)

    plans = db.scalars(
        select(ExercisePlan)
        .options(selectinload(ExercisePlan.items).selectinload(PlanExercise.exercise))
        .where(ExercisePlan.case_id == case.id)
        .order_by(ExercisePlan.version_number.desc())
    ).all()
    return [serialize_plan(db, plan) for plan in plans]


@router.post(
    "/cases/{case_id}/plans",
    response_model=ExercisePlanResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Assigned clinician creates a new draft exercise plan version",
)
def create_case_plan_draft(
    case_id: str,
    payload: PlanCreateOrUpdateRequest,
    auth: AuthContext = Depends(require_roles("clinician")),
    db: Session = Depends(get_db),
) -> ExercisePlanResponse:
    case = _load_case_or_404(db, case_id)
    _assert_assigned_clinician_for_case(db, case.id, auth.user.id)
    plan = create_draft_plan(db, case, auth.user, payload)
    return serialize_plan(db, plan)


@router.post(
    "/cases/{case_id}/plans/prepare-draft",
    response_model=ExercisePlanResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Prepare an unapproved draft plan shell from a reviewed template",
)
def prepare_case_plan_draft(
    case_id: str,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> ExercisePlanResponse:
    case = _load_case_or_404(db, case_id)
    is_owner = auth.user.role == "patient" and case.patient_id == auth.user.id
    is_assigned = auth.user.role == "clinician" and _is_clinician_assigned(
        db, case.id, auth.user.id
    )
    if not (is_owner or is_assigned):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to prepare a draft plan for this case.",
        )
    plan = prepare_template_draft_plan(db, case, auth.user)
    return serialize_plan(db, plan)


@router.patch(
    "/plans/{plan_id}",
    response_model=ExercisePlanResponse,
    summary="Assigned clinician updates an unapproved draft plan",
)
def update_plan_draft(
    plan_id: str,
    payload: PlanCreateOrUpdateRequest,
    auth: AuthContext = Depends(require_roles("clinician")),
    db: Session = Depends(get_db),
) -> ExercisePlanResponse:
    plan = load_plan_or_404(db, plan_id)
    _assert_assigned_clinician_for_case(db, plan.case_id, auth.user.id)
    updated = update_draft_plan(db, plan, auth.user, payload)
    return serialize_plan(db, updated)


@router.post(
    "/plans/{plan_id}/approve",
    response_model=ExercisePlanResponse,
    summary="Assigned clinician approves a draft exercise plan",
)
def approve_case_plan(
    plan_id: str,
    payload: ApprovePlanRequest | None = None,
    auth: AuthContext = Depends(require_roles("clinician")),
    db: Session = Depends(get_db),
) -> ExercisePlanResponse:
    plan = load_plan_or_404(db, plan_id)
    _assert_assigned_clinician_for_case(db, plan.case_id, auth.user.id)
    activate = payload.activate_immediately if payload else False
    approved = approve_plan(db, plan, auth.user, activate_immediately=activate)
    return serialize_plan(db, approved)


@router.post(
    "/plans/{plan_id}/activate",
    response_model=ExercisePlanResponse,
    summary="Assigned clinician activates an approved plan (supersedes prior active plan)",
)
def activate_case_plan(
    plan_id: str,
    auth: AuthContext = Depends(require_roles("clinician")),
    db: Session = Depends(get_db),
) -> ExercisePlanResponse:
    plan = load_plan_or_404(db, plan_id)
    _assert_assigned_clinician_for_case(db, plan.case_id, auth.user.id)
    updated = transition_plan_status(db, plan, auth.user, "active")
    return serialize_plan(db, updated)


def _assert_plan_lifecycle_permission(db: Session, plan: ExercisePlan, actor: User) -> None:
    if actor.role == "clinician":
        _assert_assigned_clinician_for_case(db, plan.case_id, actor.id)
        return
    if actor.role == "patient" and plan.plan_source in {
        "recorded_prescription",
        "demo_prescription",
    }:
        case = _load_case_or_404(db, plan.case_id)
        if case.patient_id == actor.id:
            return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have permission to change this exercise plan status.",
    )


@router.post(
    "/plans/{plan_id}/pause",
    response_model=ExercisePlanResponse,
    summary="Pause an active or prescription-ready exercise plan",
)
def pause_case_plan(
    plan_id: str,
    payload: PlanStatusActionRequest | None = None,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> ExercisePlanResponse:
    plan = load_plan_or_404(db, plan_id)
    _assert_plan_lifecycle_permission(db, plan, auth.user)
    updated = transition_plan_status(
        db, plan, auth.user, "paused", reason=payload.reason if payload else None
    )
    return serialize_plan(db, updated)


@router.post(
    "/plans/{plan_id}/resume",
    response_model=ExercisePlanResponse,
    summary="Resume a paused exercise plan",
)
def resume_case_plan(
    plan_id: str,
    payload: PlanStatusActionRequest | None = None,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> ExercisePlanResponse:
    plan = load_plan_or_404(db, plan_id)
    _assert_plan_lifecycle_permission(db, plan, auth.user)
    target = (
        "ready_from_prescription"
        if plan.plan_source in {"recorded_prescription", "demo_prescription"}
        else "active"
    )
    updated = transition_plan_status(
        db, plan, auth.user, target, reason=payload.reason if payload else None
    )
    return serialize_plan(db, updated)


@router.post(
    "/plans/{plan_id}/complete",
    response_model=ExercisePlanResponse,
    summary="Mark an active or paused plan completed",
)
def complete_case_plan(
    plan_id: str,
    payload: PlanStatusActionRequest | None = None,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> ExercisePlanResponse:
    plan = load_plan_or_404(db, plan_id)
    _assert_plan_lifecycle_permission(db, plan, auth.user)
    updated = transition_plan_status(
        db, plan, auth.user, "completed", reason=payload.reason if payload else None
    )
    return serialize_plan(db, updated)


@router.post(
    "/plans/{plan_id}/supersede",
    response_model=ExercisePlanResponse,
    summary="Assigned clinician marks an approved, active, or paused plan superseded",
)
def supersede_case_plan(
    plan_id: str,
    payload: PlanStatusActionRequest | None = None,
    auth: AuthContext = Depends(require_roles("clinician")),
    db: Session = Depends(get_db),
) -> ExercisePlanResponse:
    plan = load_plan_or_404(db, plan_id)
    _assert_assigned_clinician_for_case(db, plan.case_id, auth.user.id)
    updated = transition_plan_status(
        db, plan, auth.user, "superseded", reason=payload.reason if payload else None
    )
    return serialize_plan(db, updated)


@router.get(
    "/cases/{case_id}/today-exercises",
    response_model=TodayExercisesResponse,
    summary="Get today's approved exercises or honest awaiting/paused/expired state for a case",
)
def get_case_today_exercises(
    case_id: str,
    as_of_date: date | None = Query(default=None),
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> TodayExercisesResponse:
    case = _load_case_or_404(db, case_id)
    _assert_case_read_access(db, case, auth.user)
    return build_today_exercises(db, case, as_of_date=as_of_date)


@router.get(
    "/today-exercises",
    response_model=list[TodayExercisesResponse],
    summary="Get today's approved exercises across the signed-in patient's wrist cases",
)
def get_my_today_exercises(
    as_of_date: date | None = Query(default=None),
    auth: AuthContext = Depends(require_roles("patient")),
    db: Session = Depends(get_db),
) -> list[TodayExercisesResponse]:
    cases = db.scalars(
        select(WristCase)
        .where(WristCase.patient_id == auth.user.id)
        .order_by(WristCase.created_at.desc())
    ).all()
    return [build_today_exercises(db, case, as_of_date=as_of_date) for case in cases]
