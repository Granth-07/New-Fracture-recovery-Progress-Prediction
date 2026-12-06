from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_roles
from app.core.security import hash_password
from app.models.case import AuditEvent
from app.models.user import User
from app.schemas.auth import ClinicianSummary, ProvisionClinicianRequest, UserPublic

router = APIRouter(tags=["clinicians"])


@router.post(
    "/admin/clinicians",
    response_model=UserPublic,
    status_code=status.HTTP_201_CREATED,
    summary="Administrator-controlled clinician provisioning",
)
def provision_clinician(
    payload: ProvisionClinicianRequest,
    auth: AuthContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> UserPublic:
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    clinician = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role="clinician",
        timezone=payload.timezone,
        is_active=True,
    )
    db.add(clinician)
    db.flush()
    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action="admin.provision_clinician",
            resource_type="user",
            resource_id=clinician.id,
        )
    )
    db.commit()
    db.refresh(clinician)
    return UserPublic.model_validate(clinician)


@router.get(
    "/clinicians",
    response_model=list[ClinicianSummary],
    summary="List active clinicians available for administrator case assignment",
)
def list_clinicians(
    _auth: AuthContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> list[ClinicianSummary]:
    clinicians = db.scalars(
        select(User)
        .where(User.role == "clinician", User.is_active.is_(True))
        .order_by(User.full_name.asc())
    ).all()
    return [ClinicianSummary.model_validate(item) for item in clinicians]
