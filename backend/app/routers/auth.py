from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_client_ip, get_current_user
from app.core.rate_limit import rate_limit_auth
from app.core.security import create_access_token, generate_secure_token, hash_password, verify_password
from app.database.session import get_db
from app.models import ApprovalRequest, PasswordResetToken, Role, User
from app.schemas.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
)
from app.services.hierarchy_service import serialize_user
from app.services.notification_service import create_notification, send_email_async_safe
from app.services.workflow_service import log_activity

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.get("/managers")
def list_available_managers(
    hr_level: int = Query(default=3, ge=1, le=3),
    db: Session = Depends(get_db),
):
    """Public helper for HR registration form to populate valid reporting managers."""
    if hr_level == 3:
        target_levels = [2]
    elif hr_level == 2:
        target_levels = [1]
    else:
        target_levels = [0]

    managers = (
        db.query(User)
        .filter(
            User.hr_level.in_(target_levels),
            User.account_status == "active",
            User.is_active.is_(True),
        )
        .order_by(User.full_name.asc())
        .all()
    )
    return [
        {
            "id": m.id,
            "full_name": m.full_name,
            "designation": m.designation,
            "hr_level": m.hr_level,
            "employee_id": m.employee_id,
        }
        for m in managers
    ]


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(rate_limit_auth)])
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(func.lower(User.email) == payload.email.strip().lower()).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if user.account_status == "pending":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ACCOUNT_PENDING: Your account is awaiting manager approval.",
        )
    if user.account_status == "rejected":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ACCOUNT_REJECTED: Your registration request was rejected. Contact HR Head.",
        )
    if user.account_status == "suspended" or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ACCOUNT_SUSPENDED: Your account has been deactivated.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    log_activity(
        db, user.id, "user.login", "user", user.id,
        f"{user.full_name} signed in",
        ip_address=get_client_ip(request),
    )
    db.commit()
    db.refresh(user)

    token = create_access_token({"sub": str(user.id), "role_level": user.hr_level, "email": user.email})
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@router.post("/register", dependencies=[Depends(rate_limit_auth)])
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    if db.query(User).filter(func.lower(User.email) == payload.email.strip().lower()).first():
        raise HTTPException(status_code=400, detail="An account with this email already exists.")
    if db.query(User).filter(User.employee_id == payload.employee_id.strip()).first():
        raise HTTPException(status_code=400, detail="This Employee ID is already registered.")

    role = db.query(Role).filter(Role.level == payload.hr_level).first()
    if not role:
        raise HTTPException(status_code=400, detail="Invalid HR Level selected.")

    approver_id = payload.reporting_manager_id
    if payload.hr_level == 3:
        if not approver_id:
            raise HTTPException(status_code=400, detail="HR Executive must select a Senior HR Manager.")
        mgr = db.query(User).filter(User.id == approver_id, User.hr_level == 2, User.account_status == "active").first()
        if not mgr:
            raise HTTPException(status_code=400, detail="Selected reporting manager must be an active Senior HR Manager.")
    elif payload.hr_level == 2:
        if not approver_id:
            hr_head = db.query(User).filter(User.hr_level == 1, User.account_status == "active").first()
            approver_id = hr_head.id if hr_head else None
    elif payload.hr_level == 1:
        ceo = db.query(User).filter(User.hr_level == 0, User.account_status == "active").first()
        approver_id = ceo.id if ceo else None

    initials = "".join(p[0] for p in payload.full_name.strip().split()[:2]).upper()
    new_user = User(
        full_name=payload.full_name.strip(),
        employee_id=payload.employee_id.strip().upper(),
        email=payload.email.strip().lower(),
        phone=payload.phone.strip(),
        designation=payload.designation.strip(),
        role_id=role.id,
        hr_level=payload.hr_level,
        password_hash=hash_password(payload.password),
        account_status="pending",
        is_active=False,
        reporting_manager_id=approver_id,
        avatar_initials=initials,
        department=payload.department or "Human Resources",
    )
    db.add(new_user)
    db.flush()

    approval = ApprovalRequest(
        user_id=new_user.id,
        requested_manager_id=approver_id,
        approver_id=approver_id,
        request_type="registration",
        status="pending",
    )
    db.add(approval)
    db.flush()

    if approver_id:
        create_notification(
            db,
            recipient_id=approver_id,
            category="registration_approval",
            title=f"New Registration Pending: {new_user.full_name}",
            message=f"{new_user.full_name} ({role.name}, {new_user.employee_id}) requested account approval.",
            entity_type="approval_request",
            entity_id=approval.id,
            dedupe_key=f"reg_approval:{approval.id}",
            send_email=True,
        )

    log_activity(
        db, new_user.id, "user.register", "user", new_user.id,
        f"New {role.name} registration submitted by {new_user.full_name} (pending approval)",
        ip_address=get_client_ip(request),
    )
    db.commit()
    return {
        "message": "Registration submitted successfully. Your account is pending approval.",
        "account_status": "pending",
        "user": serialize_user(new_user),
    }


@router.get("/status")
def check_account_status(email: str = Query(...), db: Session = Depends(get_db)):
    user = db.query(User).filter(func.lower(User.email) == email.strip().lower()).first()
    if not user:
        raise HTTPException(status_code=404, detail="No account found for this email.")
    req = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.user_id == user.id)
        .order_by(ApprovalRequest.created_at.desc())
        .first()
    )
    return {
        "full_name": user.full_name,
        "employee_id": user.employee_id,
        "email": user.email,
        "designation": user.designation,
        "hr_level": user.hr_level,
        "account_status": user.account_status,
        "reporting_manager": user.reporting_manager.full_name if user.reporting_manager else None,
        "remarks": req.remarks if req else None,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.post("/forgot-password", dependencies=[Depends(rate_limit_auth)])
def forgot_password(payload: ForgotPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(func.lower(User.email) == payload.email.strip().lower()).first()
    if user:
        token = generate_secure_token(24)
        expires = datetime.now(timezone.utc) + timedelta(hours=1)
        prt = PasswordResetToken(user_id=user.id, token=token, expires_at=expires)
        db.add(prt)
        db.commit()
        send_email_async_safe(
            user.email,
            "Touchwood World RMS - Password Reset Request",
            f"Use this reset token within 1 hour: {token}",
        )
        return {
            "message": "If an account exists for that email, a password reset link/token has been issued.",
            "demo_reset_token": token,  # Helpful when email provider is not configured in dev
        }
    return {"message": "If an account exists for that email, a password reset link/token has been issued."}


@router.post("/reset-password", dependencies=[Depends(rate_limit_auth)])
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    prt = db.query(PasswordResetToken).filter(PasswordResetToken.token == payload.token).first()
    if not prt or prt.used_at is not None:
        raise HTTPException(status_code=400, detail="Invalid or already-used reset token.")
    exp = prt.expires_at if prt.expires_at.tzinfo else prt.expires_at.replace(tzinfo=timezone.utc)
    if exp < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Reset token has expired.")

    user = db.query(User).filter(User.id == prt.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    user.password_hash = hash_password(payload.new_password)
    prt.used_at = datetime.now(timezone.utc)
    log_activity(db, user.id, "user.password_reset", "user", user.id, f"{user.full_name} reset password")
    db.commit()
    return {"message": "Password reset successfully. You can now sign in."}


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    return serialize_user(current_user)


from pydantic import BaseModel, EmailStr, Field


class CEOClaimRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    employee_id: str = Field(..., min_length=2, max_length=50)
    email: EmailStr
    phone: str = Field(..., min_length=6, max_length=40)
    new_password: str = Field(..., min_length=8, max_length=128)


@router.post("/ceo-claim", response_model=TokenResponse)
def claim_ceo_profile(
    payload: CEOClaimRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One-time CEO profile claim & permanent lock. Developer never sees the real password."""
    if current_user.hr_level != 0:
        raise HTTPException(status_code=403, detail="Only the Level-0 CEO account can perform initial CEO setup.")
    if not current_user.needs_setup:
        raise HTTPException(
            status_code=403,
            detail="CEO profile has already been claimed and permanently locked.",
        )

    new_email = payload.email.strip().lower()
    new_emp_id = payload.employee_id.strip().upper()
    conflict_email = db.query(User).filter(func.lower(User.email) == new_email, User.id != current_user.id).first()
    if conflict_email:
        raise HTTPException(status_code=400, detail="Email is already used by another account.")
    conflict_emp = db.query(User).filter(User.employee_id == new_emp_id, User.id != current_user.id).first()
    if conflict_emp:
        raise HTTPException(status_code=400, detail="Employee ID is already used by another account.")

    current_user.full_name = payload.full_name.strip()
    current_user.employee_id = new_emp_id
    current_user.email = new_email
    current_user.phone = payload.phone.strip()
    current_user.password_hash = hash_password(payload.new_password)
    current_user.avatar_initials = "".join(p[0] for p in current_user.full_name.split()[:2]).upper()
    current_user.needs_setup = False  # Permanently lock!

    log_activity(
        db, current_user.id, "ceo.profile_claimed", "user", current_user.id,
        f"CEO profile claimed and permanently locked by {current_user.full_name}",
        ip_address=get_client_ip(request),
    )
    db.commit()
    db.refresh(current_user)

    token = create_access_token({"sub": str(current_user.id), "role_level": 0, "email": current_user.email})
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(current_user)}

