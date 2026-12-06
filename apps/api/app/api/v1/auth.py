from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, get_db, get_settings_dep
from app.core.config import Settings
from app.core.security import (
    LoginThrottle,
    generate_session_tokens,
    hash_password,
    verify_password,
)
from app.models.case import AuditEvent
from app.models.user import User, UserSession
from app.schemas.auth import (
    AuthSessionResponse,
    LoginRequest,
    RegisterRequest,
    UpdateTimezoneRequest,
    UserPublic,
)

router = APIRouter(prefix="/auth", tags=["auth"])

# Pre-computed Argon2id hash to equalize timing when an email is unknown.
_DUMMY_ARGON2_HASH = hash_password("dummy-timing-equalizer-password")


def _set_auth_cookies(
    response: Response,
    settings: Settings,
    raw_session_token: str,
    csrf_token: str,
) -> None:
    is_secure = settings.cookies_secure
    max_age = settings.session_ttl_hours * 3600
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_session_token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=is_secure,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        samesite="lax",
        secure=is_secure,
        path="/",
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    response.delete_cookie(key=settings.csrf_cookie_name, path="/")


def _create_user_session(
    db: Session,
    user: User,
    settings: Settings,
) -> tuple[UserSession, str]:
    raw_token, token_hash, csrf_token = generate_session_tokens()
    expires_at = datetime.now(UTC) + timedelta(hours=settings.session_ttl_hours)
    session = UserSession(
        user_id=user.id,
        token_hash=token_hash,
        csrf_token=csrf_token,
        expires_at=expires_at,
    )
    db.add(session)
    db.flush()
    return session, raw_token


@router.post(
    "/register",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new patient account",
)
def register_patient(
    payload: RegisterRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> AuthSessionResponse:
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role="patient",
        timezone=payload.timezone,
        is_active=True,
    )
    db.add(user)
    db.flush()

    session, raw_token = _create_user_session(db, user, settings)
    db.add(
        AuditEvent(
            actor_user_id=user.id,
            action="auth.register_patient",
            resource_type="user",
            resource_id=user.id,
        )
    )
    db.commit()
    db.refresh(user)
    db.refresh(session)

    _set_auth_cookies(response, settings, raw_token, session.csrf_token)
    return AuthSessionResponse(
        user=UserPublic.model_validate(user),
        csrf_token=session.csrf_token,
        expires_at=session.expires_at,
    )


@router.post(
    "/login",
    response_model=AuthSessionResponse,
    summary="Sign in with email and password",
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> AuthSessionResponse:
    throttle: LoginThrottle = request.app.state.login_throttle
    client_host = request.client.host if request.client else "unknown"
    throttle_key = f"{client_host}|{payload.email}"

    limited, retry_after = throttle.is_limited(throttle_key)
    if limited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )

    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None:
        verify_password(_DUMMY_ARGON2_HASH, payload.password)
        throttle.record_failure(throttle_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active or not verify_password(user.password_hash, payload.password):
        throttle.record_failure(throttle_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    throttle.reset(throttle_key)
    session, raw_token = _create_user_session(db, user, settings)
    db.add(
        AuditEvent(
            actor_user_id=user.id,
            action="auth.login",
            resource_type="user",
            resource_id=user.id,
        )
    )
    db.commit()
    db.refresh(session)

    _set_auth_cookies(response, settings, raw_token, session.csrf_token)
    return AuthSessionResponse(
        user=UserPublic.model_validate(user),
        csrf_token=session.csrf_token,
        expires_at=session.expires_at,
    )


@router.post("/logout", summary="Revoke current session and sign out")
def logout(
    response: Response,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, str]:
    auth.session.revoked_at = datetime.now(UTC)
    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action="auth.logout",
            resource_type="user_session",
            resource_id=auth.session.id,
        )
    )
    db.commit()
    _clear_auth_cookies(response, settings)
    return {"status": "logged_out"}


@router.get("/me", response_model=AuthSessionResponse, summary="Get current authenticated user")
def get_me(auth: AuthContext = Depends(get_auth_context)) -> AuthSessionResponse:
    return AuthSessionResponse(
        user=UserPublic.model_validate(auth.user),
        csrf_token=auth.session.csrf_token,
        expires_at=auth.session.expires_at,
    )


@router.patch(
    "/me/timezone",
    response_model=UserPublic,
    summary="Update the authenticated user's explicit IANA scheduling timezone",
)
def update_my_timezone(
    payload: UpdateTimezoneRequest,
    auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> UserPublic:
    auth.user.timezone = payload.timezone
    db.add(
        AuditEvent(
            actor_user_id=auth.user.id,
            action="auth.update_timezone",
            resource_type="user",
            resource_id=auth.user.id,
        )
    )
    db.commit()
    db.refresh(auth.user)
    return UserPublic.model_validate(auth.user)
