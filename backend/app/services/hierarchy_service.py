from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_subordinate_ids
from app.models import EmployeeHierarchy, Interview, JobApplication, User


def serialize_user(user: Optional[User]) -> Optional[Dict[str, Any]]:
    if not user:
        return None
    return {
        "id": user.id,
        "full_name": user.full_name,
        "employee_id": user.employee_id,
        "email": user.email,
        "phone": user.phone,
        "designation": user.designation,
        "hr_level": user.hr_level,
        "role_code": user.role.code if user.role else None,
        "role_name": user.role.name if user.role else None,
        "account_status": user.account_status,
        "is_active": user.is_active,
        "is_demo": user.is_demo,
        "needs_setup": bool(getattr(user, "needs_setup", False)),
        "reporting_manager_id": user.reporting_manager_id,
        "reporting_manager_name": user.reporting_manager.full_name if user.reporting_manager else None,
        "avatar_initials": user.avatar_initials or "".join(p[0] for p in user.full_name.split()[:2]).upper(),
        "department": user.department,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def assign_reporting_manager(
    db: Session,
    employee: User,
    new_manager_id: Optional[int],
    assigned_by_id: Optional[int],
    reason: str = "Reporting relationship updated",
) -> EmployeeHierarchy:
    """Close previous active hierarchy row and insert a new one to preserve history."""
    now = datetime.now(timezone.utc)
    if new_manager_id == employee.id:
        raise ValueError("An employee cannot report to themselves.")

    # Prevent cycles
    if new_manager_id is not None:
        sub_ids = get_subordinate_ids(db, employee.id, include_self=False)
        if new_manager_id in sub_ids:
            raise ValueError("Cannot assign a subordinate as reporting manager (circular hierarchy).")

    active_rows = (
        db.query(EmployeeHierarchy)
        .filter(EmployeeHierarchy.employee_id == employee.id, EmployeeHierarchy.is_active.is_(True))
        .all()
    )
    for row in active_rows:
        row.is_active = False
        row.effective_to = now

    new_edge = EmployeeHierarchy(
        employee_id=employee.id,
        manager_id=new_manager_id,
        effective_from=now,
        is_active=True,
        change_reason=reason,
        assigned_by_id=assigned_by_id,
    )
    db.add(new_edge)
    employee.reporting_manager_id = new_manager_id
    db.flush()
    return new_edge


def build_org_tree(db: Session, visible_ids: Optional[List[int]] = None) -> List[Dict[str, Any]]:
    users_q = db.query(User).filter(User.account_status.in_(["active", "pending"]))
    if visible_ids is not None:
        users_q = users_q.filter(User.id.in_(visible_ids))
    users = users_q.order_by(User.hr_level.asc(), User.full_name.asc()).all()
    user_map = {u.id: u for u in users}

    # Precompute direct stats per HR user
    app_counts = (
        db.query(JobApplication.assigned_hr_id, JobApplication.current_stage, func.count(JobApplication.id))
        .group_by(JobApplication.assigned_hr_id, JobApplication.current_stage)
        .all()
    )
    hr_stats: Dict[int, Dict[str, int]] = {}
    for hr_id, stage, cnt in app_counts:
        if hr_id is None:
            continue
        bucket = hr_stats.setdefault(hr_id, {"candidates": 0, "selected": 0, "rejected": 0, "active": 0})
        bucket["candidates"] += cnt
        if stage == "selected":
            bucket["selected"] += cnt
        elif stage == "rejected":
            bucket["rejected"] += cnt
        else:
            bucket["active"] += cnt

    int_counts = (
        db.query(Interview.interviewer_id, func.count(Interview.id))
        .filter(Interview.status == "completed")
        .group_by(Interview.interviewer_id)
        .all()
    )
    completed_interviews = {uid: cnt for uid, cnt in int_counts if uid is not None}

    children_map: Dict[Optional[int], List[User]] = {}
    for u in users:
        parent_id = u.reporting_manager_id if u.reporting_manager_id in user_map else None
        children_map.setdefault(parent_id, []).append(u)

    def _build_node(u: User) -> Dict[str, Any]:
        child_nodes = [_build_node(c) for c in children_map.get(u.id, [])]
        own = hr_stats.get(u.id, {"candidates": 0, "selected": 0, "rejected": 0, "active": 0})
        own_completed = completed_interviews.get(u.id, 0)

        team_candidates = own["candidates"] + sum(c["stats"]["team_candidates"] for c in child_nodes)
        team_selected = own["selected"] + sum(c["stats"]["team_selected"] for c in child_nodes)
        team_rejected = own["rejected"] + sum(c["stats"]["team_rejected"] for c in child_nodes)
        team_interviews = own_completed + sum(c["stats"]["team_interviews"] for c in child_nodes)
        team_size = sum(1 + c["stats"]["team_size"] for c in child_nodes)

        return {
            **serialize_user(u),
            "stats": {
                "own_candidates": own["candidates"],
                "own_selected": own["selected"],
                "own_interviews": own_completed,
                "team_candidates": team_candidates,
                "team_selected": team_selected,
                "team_rejected": team_rejected,
                "team_interviews": team_interviews,
                "team_size": team_size,
            },
            "children": child_nodes,
        }

    return [_build_node(root) for root in children_map.get(None, [])]

