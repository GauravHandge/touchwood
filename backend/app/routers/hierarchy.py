from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_visible_hr_ids, require_levels
from app.database.session import get_db
from app.models import ApprovalRequest, EmployeeHierarchy, User
from app.schemas.schemas import AccountStatusUpdateRequest, ApprovalDecisionRequest, ManagerAssignRequest
from app.services.hierarchy_service import assign_reporting_manager, build_org_tree, serialize_user
from app.services.notification_service import create_notification
from app.services.workflow_service import log_activity

router = APIRouter(prefix="/api/hierarchy", tags=["Organisation Hierarchy"])


@router.get("/tree")
def get_org_tree(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # All authenticated users can see the org chart within permitted scope;
    # CEO & HR Head see entire tree; Senior HR Manager sees their branch; Executive sees self+team peers
    if current_user.hr_level in (0, 1):
        visible = None
    else:
        visible = get_visible_hr_ids(db, current_user)
    return {"tree": build_org_tree(db, visible_ids=visible)}


@router.get("/users")
def list_hr_users(
    hr_level: Optional[int] = Query(default=None),
    account_status: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(User)
    if current_user.hr_level not in (0, 1):
        visible = get_visible_hr_ids(db, current_user)
        if visible is not None:
            q = q.filter(User.id.in_(visible))
    if hr_level is not None:
        q = q.filter(User.hr_level == hr_level)
    if account_status:
        q = q.filter(User.account_status == account_status)
    users = q.order_by(User.hr_level.asc(), User.full_name.asc()).all()
    return [serialize_user(u) for u in users]


@router.get("/interviewers")
def list_interviewers(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    users = (
        db.query(User)
        .filter(User.account_status == "active", User.is_active.is_(True))
        .order_by(User.hr_level.asc(), User.full_name.asc())
        .all()
    )
    return [serialize_user(u) for u in users]


@router.get("/approvals")
def list_approvals(
    status_filter: Optional[str] = Query(default="pending", alias="status"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1, 2])),
):
    q = db.query(ApprovalRequest)
    if status_filter and status_filter != "all":
        q = q.filter(ApprovalRequest.status == status_filter)
    # Level 2 Senior HR Manager sees only requests assigned to them or HR Executives requesting them
    if current_user.hr_level == 2:
        q = q.filter(
            (ApprovalRequest.approver_id == current_user.id)
            | (ApprovalRequest.requested_manager_id == current_user.id)
        )
    reqs = q.order_by(ApprovalRequest.created_at.desc()).all()
    out = []
    for r in reqs:
        out.append({
            "id": r.id,
            "request_type": r.request_type,
            "status": r.status,
            "remarks": r.remarks,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "decided_at": r.decided_at.isoformat() if r.decided_at else None,
            "user": serialize_user(r.user),
            "requested_manager": serialize_user(r.requested_manager),
            "approver": serialize_user(r.approver),
            "decided_by": serialize_user(r.decided_by),
        })
    return out


@router.post("/approvals/{approval_id}/decide")
def decide_approval(
    approval_id: int,
    payload: ApprovalDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1, 2])),
):
    req = db.query(ApprovalRequest).filter(ApprovalRequest.id == approval_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Approval request not found.")
    if req.status != "pending":
        raise HTTPException(status_code=400, detail=f"Request already {req.status}.")

    target_user = req.user
    if not target_user:
        raise HTTPException(status_code=404, detail="Target user not found.")

    # Hierarchy authority check
    if current_user.hr_level == 2:
        if target_user.hr_level != 3 or (
            req.approver_id != current_user.id and req.requested_manager_id != current_user.id
        ):
            raise HTTPException(status_code=403, detail="Senior HR Managers can only approve their own HR Executives.")
    elif current_user.hr_level == 1 and target_user.hr_level < 2:
        raise HTTPException(status_code=403, detail="HR Head manages Senior HR Managers and HR Executives.")

    now = datetime.now(timezone.utc)
    req.status = payload.decision
    req.remarks = payload.remarks
    req.decided_by_id = current_user.id
    req.decided_at = now

    if payload.decision == "approved":
        target_user.account_status = "active"
        target_user.is_active = True
        mgr_id = payload.assigned_manager_id or req.requested_manager_id or current_user.id
        if target_user.hr_level == 3 and mgr_id:
            assign_reporting_manager(
                db, target_user, mgr_id, current_user.id,
                reason="Initial registration approval",
            )
        elif target_user.hr_level == 2 and mgr_id:
            assign_reporting_manager(
                db, target_user, mgr_id, current_user.id,
                reason="Senior Manager approval",
            )
        elif target_user.hr_level == 1 and mgr_id:
            assign_reporting_manager(
                db, target_user, mgr_id, current_user.id,
                reason="HR Head approval",
            )
        create_notification(
            db, target_user.id, "account_status",
            "Account Approved",
            f"Welcome to Touchwood World RMS! Your account has been approved by {current_user.full_name}.",
            entity_type="user", entity_id=target_user.id,
            dedupe_key=f"acct_approved:{req.id}",
            send_email=True,
        )
    else:
        target_user.account_status = "rejected"
        target_user.is_active = False
        create_notification(
            db, target_user.id, "account_status",
            "Registration Request Rejected",
            f"Your registration request was rejected by {current_user.full_name}. Remarks: {payload.remarks or 'None'}",
            entity_type="user", entity_id=target_user.id,
            dedupe_key=f"acct_rejected:{req.id}",
            send_email=True,
        )

    log_activity(
        db, current_user.id, f"approval.{payload.decision}", "approval_request", req.id,
        f"{current_user.full_name} {payload.decision} {target_user.full_name}'s registration",
    )
    db.commit()
    return {"message": f"Registration {payload.decision}.", "user": serialize_user(target_user)}


@router.put("/users/{user_id}/manager")
def update_reporting_manager(
    user_id: int,
    payload: ManagerAssignRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1])),
):
    emp = db.query(User).filter(User.id == user_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found.")
    if emp.hr_level == 0:
        raise HTTPException(status_code=400, detail="Cannot reassign reporting manager for CEO.")

    if payload.manager_id is not None:
        mgr = db.query(User).filter(User.id == payload.manager_id, User.account_status == "active").first()
        if not mgr:
            raise HTTPException(status_code=404, detail="New reporting manager not found or inactive.")
    try:
        edge = assign_reporting_manager(
            db, emp, payload.manager_id, current_user.id,
            reason=payload.reason or "Updated by management",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    log_activity(
        db, current_user.id, "hierarchy.reassign", "user", emp.id,
        f"{current_user.full_name} updated reporting manager for {emp.full_name}",
        details={"new_manager_id": payload.manager_id, "reason": payload.reason},
    )
    db.commit()
    db.refresh(emp)
    return {
        "message": "Reporting manager updated. Historical hierarchy record preserved.",
        "user": serialize_user(emp),
        "hierarchy_edge_id": edge.id,
    }


@router.put("/users/{user_id}/status")
def update_account_status(
    user_id: int,
    payload: AccountStatusUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1])),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    if user.hr_level == 0:
        raise HTTPException(status_code=400, detail="CEO account status cannot be changed here.")

    user.account_status = payload.account_status
    user.is_active = payload.account_status == "active"
    log_activity(
        db, current_user.id, "user.status_update", "user", user.id,
        f"{current_user.full_name} set {user.full_name} status to {payload.account_status}",
        details={"reason": payload.reason},
    )
    db.commit()
    return {"message": "Account status updated.", "user": serialize_user(user)}


@router.get("/users/{user_id}/history")
def get_employee_hierarchy_history(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(EmployeeHierarchy)
        .filter(EmployeeHierarchy.employee_id == user_id)
        .order_by(EmployeeHierarchy.effective_from.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "manager_id": r.manager_id,
            "manager_name": r.manager.full_name if r.manager else "None",
            "effective_from": r.effective_from.isoformat() if r.effective_from else None,
            "effective_to": r.effective_to.isoformat() if r.effective_to else None,
            "is_active": r.is_active,
            "change_reason": r.change_reason,
            "assigned_by": r.assigned_by.full_name if r.assigned_by else None,
        }
        for r in rows
    ]

