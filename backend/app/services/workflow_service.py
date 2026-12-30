import re
from typing import Any, Dict, List, Optional
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models import ActivityLog, Candidate, JobApplication, JobPosition, User


def normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    return digits[-10:] if len(digits) >= 10 else digits


def find_duplicate_candidate(db: Session, email: str, phone: str) -> Optional[Candidate]:
    norm_email = (email or "").strip().lower()
    cand = db.query(Candidate).filter(func.lower(Candidate.email) == norm_email).first()
    if cand:
        return cand
    norm_phone = normalize_phone(phone)
    if len(norm_phone) >= 8:
        candidates = db.query(Candidate).filter(or_(Candidate.phone.contains(norm_phone))).all()
        for c in candidates:
            if normalize_phone(c.phone) == norm_phone:
                return c
    return None


def generate_candidate_code(db: Session) -> str:
    count = db.query(func.count(Candidate.id)).scalar() or 0
    return f"TW-CAND-{count + 1001:04d}"


def auto_assign_hr_executive(db: Session, job: Optional[JobPosition] = None) -> Optional[int]:
    """Smart auto-assignment: prefer matching department/location, then lowest open workload."""
    execs = (
        db.query(User)
        .filter(User.hr_level == 3, User.account_status == "active", User.is_active.is_(True))
        .all()
    )
    if not execs:
        execs = (
            db.query(User)
            .filter(User.hr_level.in_([2, 1]), User.account_status == "active", User.is_active.is_(True))
            .all()
        )
    if not execs:
        return None

    workload = dict(
        db.query(JobApplication.assigned_hr_id, func.count(JobApplication.id))
        .filter(JobApplication.current_stage.notin_(["selected", "rejected"]))
        .group_by(JobApplication.assigned_hr_id)
        .all()
    )

    if job:
        dept = (job.department or "").strip().lower()
        loc = (job.location or "").strip().lower()
        matched = [
            u for u in execs
            if (dept and dept in (u.department or "").lower())
            or (dept and dept in (u.designation or "").lower())
            or (loc and loc in (u.designation or "").lower())
        ]
        if matched:
            matched.sort(key=lambda u: workload.get(u.id, 0))
            return matched[0].id

    execs.sort(key=lambda u: workload.get(u.id, 0))
    return execs[0].id


def log_activity(
    db: Session,
    actor_id: Optional[int],
    action: str,
    entity_type: str,
    entity_id: Optional[int],
    summary: str,
    details: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> ActivityLog:
    entry = ActivityLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary,
        details_json=details,
        ip_address=ip_address,
    )
    db.add(entry)
    db.flush()
    return entry


def get_sorted_rounds_for_job(job: JobPosition) -> List[Any]:
    return sorted([r for r in job.rounds if r.is_active], key=lambda r: r.round_order)


STAGE_LABELS = {
    "application_submitted": "Application Submitted",
    "hr_screening": "HR Screening",
    "shortlisted": "Shortlisted",
    "interview_in_progress": "Interview In Progress",
    "final_hr_round": "Final HR Round",
    "selected": "Selected",
    "rejected": "Rejected",
    "on_hold": "On Hold",
}

