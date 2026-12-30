from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_levels
from app.database.session import get_db
from app.models import InterviewRound, JobApplication, JobPosition, User
from app.schemas.schemas import JobCreateRequest, JobUpdateRequest, RoundsReplaceRequest
from app.services.workflow_service import log_activity

router = APIRouter(prefix="/api/jobs", tags=["Job Positions"])


def serialize_job(job: JobPosition, app_count: int = 0) -> dict:
    return {
        "id": job.id,
        "title": job.title,
        "code": job.code,
        "department": job.department,
        "location": job.location,
        "employment_type": job.employment_type,
        "experience_min": job.experience_min,
        "experience_max": job.experience_max,
        "salary_range": job.salary_range,
        "description": job.description,
        "requirements": job.requirements,
        "required_skills": job.required_skills or [],
        "status": job.status,
        "openings": job.openings,
        "applications_count": app_count,
        "is_demo": job.is_demo,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "rounds": [
            {
                "id": r.id,
                "round_order": r.round_order,
                "round_name": r.round_name,
                "round_type": r.round_type,
                "description": r.description,
                "duration_minutes": r.duration_minutes,
                "is_final": r.is_final,
                "is_active": r.is_active,
            }
            for r in sorted([x for x in job.rounds if x.is_active], key=lambda x: x.round_order)
        ],
    }


@router.get("/public")
def list_public_jobs(db: Session = Depends(get_db)):
    """Public open job list for candidate application form (no auth required)."""
    jobs = (
        db.query(JobPosition)
        .filter(JobPosition.status == "open")
        .order_by(JobPosition.title.asc())
        .all()
    )
    return [serialize_job(j) for j in jobs]


@router.get("")
def list_jobs(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(JobPosition)
    if status_filter:
        q = q.filter(JobPosition.status == status_filter)
    jobs = q.order_by(JobPosition.created_at.desc()).all()
    counts = dict(
        db.query(JobApplication.job_position_id, func.count(JobApplication.id))
        .group_by(JobApplication.job_position_id)
        .all()
    )
    return [serialize_job(j, counts.get(j.id, 0)) for j in jobs]


@router.get("/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    job = db.query(JobPosition).filter(JobPosition.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job position not found.")
    count = db.query(func.count(JobApplication.id)).filter(JobApplication.job_position_id == job.id).scalar() or 0
    return serialize_job(job, count)


@router.post("")
def create_job(
    payload: JobCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1, 2])),
):
    count = db.query(func.count(JobPosition.id)).scalar() or 0
    code = (payload.code or f"TW-JOB-{count + 101}").strip().upper()
    if db.query(JobPosition).filter(JobPosition.code == code).first():
        code = f"{code}-{count + 1}"

    job = JobPosition(
        title=payload.title.strip(),
        code=code,
        department=payload.department.strip(),
        location=payload.location.strip(),
        employment_type=payload.employment_type,
        experience_min=payload.experience_min,
        experience_max=payload.experience_max,
        salary_range=payload.salary_range,
        description=payload.description.strip(),
        requirements=payload.requirements,
        required_skills=payload.required_skills,
        openings=payload.openings,
        status=payload.status,
        created_by_id=current_user.id,
    )
    db.add(job)
    db.flush()

    rounds_in = payload.rounds or [
        {"round_order": 1, "round_name": "Interview Round 1", "round_type": "technical", "duration_minutes": 45, "is_final": False},
        {"round_order": 2, "round_name": "Interview Round 2", "round_type": "managerial", "duration_minutes": 45, "is_final": False},
        {"round_order": 3, "round_name": "Final HR Round", "round_type": "hr", "duration_minutes": 30, "is_final": True},
    ]
    for r in rounds_in:
        rd = r.model_dump() if hasattr(r, "model_dump") else dict(r)
        db.add(InterviewRound(job_position_id=job.id, **rd))

    log_activity(
        db, current_user.id, "job.created", "job_position", job.id,
        f"{current_user.full_name} created job position '{job.title}' ({job.code})",
    )
    db.commit()
    db.refresh(job)
    return serialize_job(job, 0)


@router.put("/{job_id}")
def update_job(
    job_id: int,
    payload: JobUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1, 2])),
):
    job = db.query(JobPosition).filter(JobPosition.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job position not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(job, k, v)
    log_activity(
        db, current_user.id, "job.updated", "job_position", job.id,
        f"{current_user.full_name} updated job position '{job.title}'",
    )
    db.commit()
    db.refresh(job)
    return serialize_job(job)


@router.put("/{job_id}/rounds")
def configure_rounds(
    job_id: int,
    payload: RoundsReplaceRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1, 2])),
):
    """Safely update configurable interview rounds for a job position while preserving historical round rows."""
    job = db.query(JobPosition).filter(JobPosition.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job position not found.")

    orders = [r.round_order for r in payload.rounds]
    if len(orders) != len(set(orders)):
        raise HTTPException(status_code=400, detail="Round orders must be unique.")

    existing_by_order = {r.round_order: r for r in job.rounds}
    keep_orders = set(orders)
    for order, existing in existing_by_order.items():
        if order not in keep_orders:
            existing.is_active = False

    for r in payload.rounds:
        if r.round_order in existing_by_order:
            ex = existing_by_order[r.round_order]
            ex.round_name = r.round_name
            ex.round_type = r.round_type
            ex.description = r.description
            ex.duration_minutes = r.duration_minutes
            ex.is_final = r.is_final
            ex.is_active = True
        else:
            db.add(InterviewRound(job_position_id=job.id, **r.model_dump()))

    log_activity(
        db, current_user.id, "job.rounds_configured", "job_position", job.id,
        f"{current_user.full_name} configured {len(payload.rounds)} interview rounds for '{job.title}'",
    )
    db.commit()
    db.refresh(job)
    return serialize_job(job)

