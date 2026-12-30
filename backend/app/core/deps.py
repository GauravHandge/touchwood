from typing import Iterable, List, Optional, Set
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.database.session import get_db
from app.models import EmployeeHierarchy, User

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    token: Optional[str] = None
    if credentials and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    elif request.query_params.get("token"):
        token = request.query_params.get("token")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please log in.",
        )

    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token.",
        )

    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject.")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account not found.")

    if user.account_status != "active" or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Account is {user.account_status}. Active approval is required.",
        )
    return user


def require_levels(allowed_levels: Iterable[int]):
    allowed = set(allowed_levels)

    def _checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.hr_level not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )
        return current_user

    return _checker


def get_subordinate_ids(db: Session, manager_id: int, include_self: bool = True) -> List[int]:
    """Traverse active employee_hierarchy edges to get all direct and indirect reports."""
    rows = (
        db.query(EmployeeHierarchy.manager_id, EmployeeHierarchy.employee_id)
        .filter(EmployeeHierarchy.is_active.is_(True))
        .all()
    )
    children_map = {}
    for m_id, e_id in rows:
        if m_id is not None:
            children_map.setdefault(m_id, []).append(e_id)

    visited: Set[int] = set()
    stack = [manager_id]
    while stack:
        node = stack.pop()
        for child in children_map.get(node, []):
            if child not in visited:
                visited.add(child)
                stack.append(child)

    if include_self:
        visited.add(manager_id)
    return sorted(visited)


def get_visible_hr_ids(db: Session, current_user: User) -> Optional[List[int]]:
    """
    Return None when user can view all data (CEO & HR Head),
    or a list of permitted HR user IDs for Senior HR Manager (team) and HR Executive (self).
    """
    if current_user.hr_level in (0, 1):
        return None
    if current_user.hr_level == 2:
        return get_subordinate_ids(db, current_user.id, include_self=True)
    return [current_user.id]


def can_access_application(db: Session, current_user: User, assigned_hr_id: Optional[int]) -> bool:
    visible = get_visible_hr_ids(db, current_user)
    if visible is None:
        return True
    if assigned_hr_id is None:
        return current_user.hr_level == 2
    return assigned_hr_id in visible


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

