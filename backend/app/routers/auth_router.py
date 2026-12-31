from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.auth import (
    bearer_scheme,
    create_access_token,
    decode_access_token,
    get_current_user,
    hash_password,
    require_role,
    verify_password,
)
from app.config import settings
from app.database import get_db
from app.models import LeaveBalance, RevokedToken, RoleEnum, User
from app.rate_limit import get_client_ip, login_email_fail_limiter, login_ip_limiter
from app.schemas import LoginRequest, TokenResponse, UserCreate, UserResponse

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    """Verify email and password with IP and per-email temporary rate limits."""
    client_ip = get_client_ip(request)
    login_ip_limiter.check_and_hit(
        key=f"ip:{client_ip}",
        limit=settings.login_rate_limit_per_minute,
        window_seconds=60,
        detail="Too many login attempts from this IP. Please try again in a minute.",
    )

    email_key = f"email:{payload.email.strip().lower()}"
    login_email_fail_limiter.check_only(
        key=email_key,
        limit=settings.login_fail_limit_per_email,
        window_seconds=settings.login_fail_window_seconds,
        detail="Too many failed login attempts for this account. Please try again later.",
    )

    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        login_email_fail_limiter.record_hit(email_key, settings.login_fail_window_seconds)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    login_email_fail_limiter.clear_key(email_key)
    token = create_access_token(user)
    return TokenResponse(access_token=token, user=user)


@router.post("/auth/logout")
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke the current JWT token so it can no longer be used."""
    payload = decode_access_token(credentials.credentials)
    jti = payload["jti"]
    expires_at = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)

    if db.query(RevokedToken).filter(RevokedToken.jti == jti).first() is None:
        db.add(RevokedToken(jti=jti, expires_at=expires_at))
        db.commit()

    return {"message": "Logged out successfully"}


@router.get("/auth/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    """Return the currently logged-in user's details."""
    return current_user


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_role(RoleEnum.admin)),
):
    """Admin-only endpoint to create employee, approver, or admin accounts."""
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )

    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.flush()
    db.add(LeaveBalance(user_id=user.id, annual_days_remaining=settings.default_leave_balance))
    db.commit()
    db.refresh(user)
    return user
