from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.database.session import get_db
from app.models import Notification, User
from app.services.notification_service import run_reminder_and_feedback_alerts

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


@router.get("")
def list_notifications(
    category: Optional[str] = Query(default=None),
    unread_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(Notification).filter(Notification.recipient_id == current_user.id)
    if category and category != "all":
        q = q.filter(Notification.category == category)
    if unread_only:
        q = q.filter(Notification.is_read.is_(False))
    items = q.order_by(Notification.created_at.desc()).limit(100).all()
    unread_count = (
        db.query(func.count(Notification.id))
        .filter(Notification.recipient_id == current_user.id, Notification.is_read.is_(False))
        .scalar() or 0
    )
    return {
        "unread_count": unread_count,
        "items": [
            {
                "id": n.id,
                "category": n.category,
                "title": n.title,
                "message": n.message,
                "entity_type": n.entity_type,
                "entity_id": n.entity_id,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in items
        ],
    }


@router.get("/unread-count")
def get_unread_count(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cnt = (
        db.query(func.count(Notification.id))
        .filter(Notification.recipient_id == current_user.id, Notification.is_read.is_(False))
        .scalar() or 0
    )
    return {"unread_count": cnt}


@router.put("/{notif_id}/read")
def mark_read(
    notif_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    n = db.query(Notification).filter(Notification.id == notif_id, Notification.recipient_id == current_user.id).first()
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found.")
    n.is_read = True
    n.read_at = datetime.now(timezone.utc)
    db.commit()
    return {"message": "Marked as read."}


@router.put("/read-all")
def mark_all_read(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    (
        db.query(Notification)
        .filter(Notification.recipient_id == current_user.id, Notification.is_read.is_(False))
        .update({"is_read": True, "read_at": now})
    )
    db.commit()
    return {"message": "All notifications marked as read."}


@router.post("/run-automations")
def trigger_automations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = run_reminder_and_feedback_alerts(db)
    return {"message": "Automation scan completed.", **result}

