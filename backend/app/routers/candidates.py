import json
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import can_access_application, get_client_ip, get_current_user, get_visible_hr_ids
from app.core.rate_limit import rate_limit_public_apply
from app.database.session import get_db
from app.models import (
    ActivityLog,
    Candidate,
    CandidateDocument,
    Interview,
    JobApplication,
    JobPosition,
    User,
)
from app.schemas.schemas import (
    AssignHRRequest,
    CandidateUpdateRequest,
    ResumeAnalysisSaveRequest,
    ScreeningDecisionRequest,
)
from app.services.automation_service import build_whatsapp_url, run_auto_ai_for_application
from app.services.notification_service import create_notification, send_email_async_safe
from app.services.resume_service import save_resume_upload
from app.services.workflow_service import (
    auto_assign_hr_executive,
    find_duplicate_candidate,
    generate_candidate_code,
    get_sorted_rounds_for_job,
    log_activity,
)

router = APIRouter(prefix="/api/candidates", tags=["Candidates"])
settings = get_settings()


def _parse_skills(raw: str) -> List[str]:
    if not raw:
        return []
    text = raw.strip()
    if text.startswith("["):
        try:
            arr = json.loads(text)
            return [str(x).strip() for x in arr if str(x).strip()]
        except Exception:
            pass
    return [s.strip() for s in text.replace(";", ",").split(",") if s.strip()]


def compute_next_step(app: JobApplication) -> dict:
    """Compute a crystal-clear, unambiguous next step for any candidate application."""
    if app.current_stage == "selected":
        return {"code": "selected", "label": "Selected ✓", "round_id": None, "round_order": None, "round_name": None, "interviewer_id": None, "interviewer_name": None, "interview_id": None, "scheduled_at": None, "mode": None, "meeting_link": None}
    if app.current_stage == "rejected":
        return {"code": "rejected", "label": "Rejected", "round_id": None, "round_order": None, "round_name": None, "interviewer_id": None, "interviewer_name": None, "interview_id": None, "scheduled_at": None, "mode": None, "meeting_link": None}
    if app.current_stage == "on_hold":
        return {"code": "on_hold", "label": "On Hold", "round_id": None, "round_order": None, "round_name": None, "interviewer_id": None, "interviewer_name": None, "interview_id": None, "scheduled_at": None, "mode": None, "meeting_link": None}
    if app.screening_status in ("pending", "hr_screening") or app.unlocked_round_order == 0:
        return {
            "code": "needs_screening",
            "label": "Pending HR Screening",
            "round_id": None, "round_order": 0, "round_name": "HR Screening",
            "interviewer_id": app.assigned_hr_id,
            "interviewer_name": app.assigned_hr.full_name if app.assigned_hr else "Unassigned",
            "interview_id": None, "scheduled_at": None, "mode": None, "meeting_link": None,
        }

    rounds = get_sorted_rounds_for_job(app.job_position) if app.job_position else []
    passed_round_ids = set()
    for iv in app.interviews:
        if any(f.decision == "pass" for f in iv.feedbacks):
            passed_round_ids.add(iv.round_id)

    # Pick the first active round that hasn't been passed yet
    current_rd = next((r for r in rounds if r.id not in passed_round_ids), None)
    if not current_rd:
        return {"code": "ready_final", "label": "All Rounds Passed", "round_id": None, "round_order": None, "round_name": None, "interviewer_id": None, "interviewer_name": None, "interview_id": None, "scheduled_at": None, "mode": None, "meeting_link": None}

    # Check if there is an active scheduled/rescheduled interview (without feedback) for current_rd
    active_ivs = [
        iv for iv in app.interviews
        if iv.round_id == current_rd.id and iv.status in ("scheduled", "rescheduled") and not iv.feedbacks
    ]
    if active_ivs:
        active_ivs.sort(key=lambda x: x.scheduled_at, reverse=True)
        iv = active_ivs[0]
        return {
            "code": "scheduled",
            "label": f"{current_rd.round_name} — Scheduled",
            "round_id": current_rd.id,
            "round_order": current_rd.round_order,
            "round_name": current_rd.round_name,
            "is_final": current_rd.is_final,
            "interviewer_id": iv.interviewer_id,
            "interviewer_name": iv.interviewer.full_name if iv.interviewer else "Unassigned",
            "interview_id": iv.id,
            "scheduled_at": iv.scheduled_at.isoformat() if iv.scheduled_at else None,
            "mode": iv.mode,
            "meeting_link": iv.meeting_link,
        }

    # Check completed interview awaiting feedback
    pending_fb_ivs = [
        iv for iv in app.interviews
        if iv.round_id == current_rd.id and iv.status == "completed" and not iv.feedbacks
    ]
    if pending_fb_ivs:
        iv = pending_fb_ivs[0]
        return {
            "code": "pending_feedback",
            "label": f"{current_rd.round_name} — Feedback Pending",
            "round_id": current_rd.id,
            "round_order": current_rd.round_order,
            "round_name": current_rd.round_name,
            "is_final": current_rd.is_final,
            "interviewer_id": iv.interviewer_id,
            "interviewer_name": iv.interviewer.full_name if iv.interviewer else "Unassigned",
            "interview_id": iv.id,
            "scheduled_at": iv.scheduled_at.isoformat() if iv.scheduled_at else None,
            "mode": iv.mode,
            "meeting_link": iv.meeting_link,
        }

    return {
        "code": "needs_schedule",
        "label": f"Next: Schedule {current_rd.round_name}",
        "round_id": current_rd.id,
        "round_order": current_rd.round_order,
        "round_name": current_rd.round_name,
        "is_final": current_rd.is_final,
        "interviewer_id": None,
        "interviewer_name": None,
        "interview_id": None,
        "scheduled_at": None,
        "mode": None,
        "meeting_link": None,
    }


def serialize_application_summary(app: JobApplication) -> dict:
    c = app.candidate
    j = app.job_position
    hr = app.assigned_hr
    ns = compute_next_step(app)
    return {
        "application_id": app.id,
        "candidate_id": c.id if c else None,
        "candidate_code": c.candidate_code if c else None,
        "full_name": c.full_name if c else None,
        "email": c.email if c else None,
        "phone": c.phone if c else None,
        "location": c.location if c else None,
        "total_experience": c.total_experience if c else 0,
        "relevant_experience": c.relevant_experience if c else 0,
        "current_company": c.current_company if c else None,
        "notice_period": c.notice_period if c else None,
        "technical_skills": c.technical_skills if c else [],
        "source": c.source if c else None,
        "is_demo": c.is_demo if c else False,
        "job_position_id": j.id if j else None,
        "job_title": j.title if j else None,
        "department": j.department if j else None,
        "assigned_hr_id": app.assigned_hr_id,
        "assigned_hr_name": hr.full_name if hr else "Unassigned",
        "current_stage": app.current_stage,
        "screening_status": app.screening_status,
        "unlocked_round_order": app.unlocked_round_order,
        "final_decision": app.final_decision,
        "match_score": app.match_score,
        "next_step": ns,
        "applied_at": app.applied_at.isoformat() if app.applied_at else None,
        "updated_at": app.updated_at.isoformat() if app.updated_at else None,
    }


@router.post("/public/apply", dependencies=[Depends(rate_limit_public_apply)])
async def public_apply(
    request: Request,
    background_tasks: BackgroundTasks,
    full_name: str = Form(...),
    email: str = Form(...),
    phone: str = Form(...),
    location: str = Form(...),
    job_position_id: int = Form(...),
    total_experience: float = Form(0.0),
    relevant_experience: float = Form(0.0),
    current_company: Optional[str] = Form(None),
    current_salary: Optional[str] = Form(None),
    expected_salary: Optional[str] = Form(None),
    notice_period: Optional[str] = Form(None),
    education: Optional[str] = Form(None),
    university: Optional[str] = Form(None),
    graduation_year: Optional[int] = Form(None),
    technical_skills: str = Form(""),
    professional_skills: str = Form(""),
    resume: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
):
    """Public candidate submission endpoint — NO HR login required."""
    job = db.query(JobPosition).filter(JobPosition.id == job_position_id, JobPosition.status == "open").first()
    if not job:
        raise HTTPException(status_code=404, detail="Selected job position is not open for applications.")

    tech_list = _parse_skills(technical_skills)
    prof_list = _parse_skills(professional_skills)

    duplicate = find_duplicate_candidate(db, email, phone)
    is_duplicate = duplicate is not None

    if duplicate:
        existing_app = (
            db.query(JobApplication)
            .filter(JobApplication.candidate_id == duplicate.id, JobApplication.job_position_id == job.id)
            .first()
        )
        if existing_app:
            return {
                "duplicate": True,
                "message": "An application from this email/phone already exists for this position. Your persistent profile has been retained.",
                "candidate_code": duplicate.candidate_code,
                "application_id": existing_app.id,
            }
        candidate = duplicate
    else:
        candidate = Candidate(
            candidate_code=generate_candidate_code(db),
            full_name=full_name.strip(),
            email=email.strip().lower(),
            phone=phone.strip(),
            location=location.strip(),
            total_experience=total_experience,
            relevant_experience=relevant_experience,
            current_company=current_company,
            current_salary=current_salary,
            expected_salary=expected_salary,
            notice_period=notice_period,
            education=education,
            university=university,
            graduation_year=graduation_year,
            technical_skills=tech_list,
            professional_skills=prof_list,
            source="public_form",
        )
        db.add(candidate)
        db.flush()

    if resume and resume.filename:
        orig, stored, mime, size, text = await save_resume_upload(resume)
        db.add(CandidateDocument(
            candidate_id=candidate.id,
            doc_type="resume",
            original_filename=orig,
            stored_filename=stored,
            mime_type=mime,
            file_size=size,
            extracted_text=text,
        ))

    assigned_hr_id = auto_assign_hr_executive(db, job=job)
    app = JobApplication(
        candidate_id=candidate.id,
        job_position_id=job.id,
        assigned_hr_id=assigned_hr_id,
        current_stage="application_submitted",
        screening_status="pending",
    )
    db.add(app)
    db.flush()

    if assigned_hr_id:
        create_notification(
            db, assigned_hr_id, "new_candidate",
            f"New Candidate: {candidate.full_name}",
            f"{candidate.full_name} applied for {job.title} via the public application form.",
            entity_type="application", entity_id=app.id,
            dedupe_key=f"new_cand:{app.id}",
            send_email=True,
        )

    send_email_async_safe(
        candidate.email,
        f"Application Received — {job.title} at Touchwood World",
        f"Dear {candidate.full_name},\n\nThank you for applying for {job.title} at Touchwood World!\n"
        f"Your Reference ID is: {candidate.candidate_code}\n\nOur HR team will review your profile shortly.\n\nWarm regards,\nTouchwood World HR",
    )

    log_activity(
        db, None, "candidate.public_apply", "candidate", candidate.id,
        f"{candidate.full_name} applied for {job.title}" + (" (existing profile linked)" if is_duplicate else ""),
        ip_address=get_client_ip(request),
    )
    db.commit()
    background_tasks.add_task(run_auto_ai_for_application, app.id)
    return {
        "duplicate": is_duplicate,
        "message": "Application submitted successfully! Touchwood World HR team will review your profile shortly.",
        "candidate_code": candidate.candidate_code,
        "application_id": app.id,
        "job_title": job.title,
    }


@router.post("/manual")
async def create_candidate_manual(
    request: Request,
    background_tasks: BackgroundTasks,
    full_name: str = Form(...),
    email: str = Form(...),
    phone: str = Form(...),
    location: str = Form(...),
    job_position_id: int = Form(...),
    total_experience: float = Form(0.0),
    relevant_experience: float = Form(0.0),
    current_company: Optional[str] = Form(None),
    current_salary: Optional[str] = Form(None),
    expected_salary: Optional[str] = Form(None),
    notice_period: Optional[str] = Form(None),
    education: Optional[str] = Form(None),
    university: Optional[str] = Form(None),
    graduation_year: Optional[int] = Form(None),
    technical_skills: str = Form(""),
    professional_skills: str = Form(""),
    notes: Optional[str] = Form(None),
    assigned_hr_id: Optional[int] = Form(None),
    resume: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    job = db.query(JobPosition).filter(JobPosition.id == job_position_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job position not found.")

    duplicate = find_duplicate_candidate(db, email, phone)
    if duplicate:
        existing_app = (
            db.query(JobApplication)
            .filter(JobApplication.candidate_id == duplicate.id, JobApplication.job_position_id == job.id)
            .first()
        )
        if existing_app:
            raise HTTPException(
                status_code=409,
                detail=f"Duplicate candidate detected: {duplicate.full_name} ({duplicate.candidate_code}) already applied for {job.title}.",
            )
        candidate = duplicate
    else:
        candidate = Candidate(
            candidate_code=generate_candidate_code(db),
            full_name=full_name.strip(),
            email=email.strip().lower(),
            phone=phone.strip(),
            location=location.strip(),
            total_experience=total_experience,
            relevant_experience=relevant_experience,
            current_company=current_company,
            current_salary=current_salary,
            expected_salary=expected_salary,
            notice_period=notice_period,
            education=education,
            university=university,
            graduation_year=graduation_year,
            technical_skills=_parse_skills(technical_skills),
            professional_skills=_parse_skills(professional_skills),
            notes=notes,
            source="manual",
            created_by_id=current_user.id,
        )
        db.add(candidate)
        db.flush()

    if resume and resume.filename:
        orig, stored, mime, size, text = await save_resume_upload(resume)
        db.add(CandidateDocument(
            candidate_id=candidate.id,
            doc_type="resume",
            original_filename=orig,
            stored_filename=stored,
            mime_type=mime,
            file_size=size,
            extracted_text=text,
            uploaded_by_id=current_user.id,
        ))

    assignee = assigned_hr_id or (current_user.id if current_user.hr_level == 3 else auto_assign_hr_executive(db, job=job))
    app = JobApplication(
        candidate_id=candidate.id,
        job_position_id=job.id,
        assigned_hr_id=assignee,
        current_stage="application_submitted",
        screening_status="pending",
    )
    db.add(app)
    db.flush()

    if assignee and assignee != current_user.id:
        create_notification(
            db, assignee, "candidate_assigned",
            f"Candidate Assigned: {candidate.full_name}",
            f"{current_user.full_name} assigned {candidate.full_name} ({job.title}) to you.",
            entity_type="application", entity_id=app.id,
            dedupe_key=f"cand_assigned:{app.id}:{assignee}",
            send_email=True,
        )

    log_activity(
        db, current_user.id, "candidate.manual_create", "candidate", candidate.id,
        f"{current_user.full_name} added candidate {candidate.full_name} for {job.title}",
        ip_address=get_client_ip(request),
    )
    db.commit()
    db.refresh(app)
    background_tasks.add_task(run_auto_ai_for_application, app.id)
    return serialize_application_summary(app)


@router.get("")
def list_candidates(
    search: Optional[str] = Query(default=None),
    stage: Optional[str] = Query(default=None),
    job_position_id: Optional[int] = Query(default=None),
    assigned_hr_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(JobApplication).join(Candidate).join(JobPosition)
    visible = get_visible_hr_ids(db, current_user)
    if visible is not None:
        # Also allow assigned interviewers to see candidates they are assigned to interview
        iv_app_ids = [
            row[0] for row in db.query(Interview.application_id)
            .filter(Interview.interviewer_id == current_user.id)
            .all()
        ]
        if iv_app_ids:
            q = q.filter(or_(JobApplication.assigned_hr_id.in_(visible), JobApplication.id.in_(iv_app_ids)))
        else:
            q = q.filter(JobApplication.assigned_hr_id.in_(visible))
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(
            or_(
                Candidate.full_name.ilike(like),
                Candidate.email.ilike(like),
                Candidate.phone.ilike(like),
                Candidate.candidate_code.ilike(like),
                JobPosition.title.ilike(like),
                Candidate.location.ilike(like),
            )
        )
    if stage and stage != "all":
        q = q.filter(JobApplication.current_stage == stage)
    if job_position_id:
        q = q.filter(JobApplication.job_position_id == job_position_id)
    if assigned_hr_id:
        q = q.filter(JobApplication.assigned_hr_id == assigned_hr_id)

    apps = q.order_by(JobApplication.applied_at.desc()).all()
    return [serialize_application_summary(a) for a in apps]


@router.get("/check-duplicate")
def check_duplicate(
    email: str = Query(default=""),
    phone: str = Query(default=""),
    db: Session = Depends(get_db),
):
    dup = find_duplicate_candidate(db, email, phone)
    if not dup:
        return {"duplicate": False}
    return {
        "duplicate": True,
        "candidate_code": dup.candidate_code,
        "full_name": dup.full_name,
        "message": f"Existing profile found ({dup.candidate_code}). Submitting for a new job links to your persistent profile.",
    }


@router.get("/{application_id}")
def get_candidate_detail(
    application_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    app = db.query(JobApplication).filter(JobApplication.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    is_interviewer_on_app = any(iv.interviewer_id == current_user.id for iv in app.interviews)
    if not can_access_application(db, current_user, app.assigned_hr_id) and not is_interviewer_on_app:
        raise HTTPException(status_code=403, detail="You do not have access to this candidate.")

    c = app.candidate
    j = app.job_position
    rounds = get_sorted_rounds_for_job(j)

    interviews_out = []
    passed_round_ids = set()
    failed_round_ids = set()
    active_round_map = {}
    for iv in sorted(app.interviews, key=lambda x: (x.round_order, x.scheduled_at)):
        fbs = [
            {
                "id": f.id,
                "technical_knowledge": f.technical_knowledge,
                "communication": f.communication,
                "problem_solving": f.problem_solving,
                "relevant_experience": f.relevant_experience,
                "overall_rating": f.overall_rating,
                "notes": f.notes,
                "decision": f.decision,
                "ai_summary_json": f.ai_summary_json,
                "ai_approved": f.ai_approved,
                "submitted_by_id": f.submitted_by_id,
                "submitted_by_name": f.submitted_by.full_name if f.submitted_by else None,
                "submitted_at": f.submitted_at.isoformat() if f.submitted_at else None,
            }
            for f in iv.feedbacks
        ]
        if any(f["decision"] == "pass" for f in fbs):
            passed_round_ids.add(iv.round_id)
        if any(f["decision"] == "fail" for f in fbs):
            failed_round_ids.add(iv.round_id)
        if iv.status in ("scheduled", "rescheduled") and not fbs:
            active_round_map[iv.round_id] = iv

        interviews_out.append({
            "id": iv.id,
            "round_id": iv.round_id,
            "round_order": iv.round_order,
            "round_name": iv.round_name,
            "interviewer_id": iv.interviewer_id,
            "interviewer_name": iv.interviewer.full_name if iv.interviewer else "Unassigned",
            "can_edit": (iv.interviewer_id == current_user.id),
            "scheduled_at": iv.scheduled_at.isoformat() if iv.scheduled_at else None,
            "duration_minutes": iv.duration_minutes,
            "mode": iv.mode,
            "meeting_link": iv.meeting_link,
            "location": iv.location,
            "status": iv.status,
            "cancellation_reason": iv.cancellation_reason,
            "notes": iv.notes,
            "reschedule_count": iv.reschedule_count,
            "feedbacks": fbs,
        })

    docs = [
        {
            "id": d.id,
            "doc_type": d.doc_type,
            "original_filename": d.original_filename,
            "file_size": d.file_size,
            "mime_type": d.mime_type,
            "has_extracted_text": bool(d.extracted_text),
            "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
        }
        for d in c.documents
    ]

    logs = (
        db.query(ActivityLog)
        .filter(
            or_(
                (ActivityLog.entity_type == "candidate") & (ActivityLog.entity_id == c.id),
                (ActivityLog.entity_type == "application") & (ActivityLog.entity_id == app.id),
            )
        )
        .order_by(ActivityLog.created_at.desc())
        .limit(50)
        .all()
    )

    rounds_out = []
    for r in rounds:
        status_key = "locked"
        assigned_name = None
        if r.id in passed_round_ids:
            status_key = "passed"
        elif r.id in failed_round_ids:
            status_key = "failed"
        elif r.id in active_round_map:
            status_key = "scheduled"
            assigned_name = active_round_map[r.id].interviewer.full_name if active_round_map[r.id].interviewer else None
        elif app.unlocked_round_order >= r.round_order:
            status_key = "ready_to_schedule"
        rounds_out.append({
            "id": r.id,
            "round_order": r.round_order,
            "round_name": r.round_name,
            "round_type": r.round_type,
            "duration_minutes": r.duration_minutes,
            "is_final": r.is_final,
            "unlocked": app.unlocked_round_order >= r.round_order,
            "status": status_key,
            "assigned_interviewer_name": assigned_name,
        })

    return {
        "application": {
            **serialize_application_summary(app),
            "screening_notes": app.screening_notes,
            "screened_by_name": app.screened_by.full_name if app.screened_by else None,
            "screened_at": app.screened_at.isoformat() if app.screened_at else None,
            "final_decision_at": app.final_decision_at.isoformat() if app.final_decision_at else None,
            "can_edit_screening": (app.assigned_hr_id == current_user.id or app.assigned_hr_id is None),
            "resume_analysis_json": app.resume_analysis_json,
            "match_analysis_json": app.match_analysis_json,
            "ai_questions_json": app.ai_questions_json,
        },
        "candidate": {
            "id": c.id,
            "candidate_code": c.candidate_code,
            "full_name": c.full_name,
            "email": c.email,
            "phone": c.phone,
            "location": c.location,
            "total_experience": c.total_experience,
            "relevant_experience": c.relevant_experience,
            "current_company": c.current_company,
            "current_salary": c.current_salary,
            "expected_salary": c.expected_salary,
            "notice_period": c.notice_period,
            "education": c.education,
            "university": c.university,
            "graduation_year": c.graduation_year,
            "technical_skills": c.technical_skills or [],
            "professional_skills": c.professional_skills or [],
            "source": c.source,
            "notes": c.notes,
            "whatsapp_url": build_whatsapp_url(c.phone, f"Hi {c.full_name}, this is Touchwood World HR regarding your application for {j.title} ({c.candidate_code})."),
            "is_demo": c.is_demo,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        },
        "job": {
            "id": j.id,
            "title": j.title,
            "code": j.code,
            "department": j.department,
            "location": j.location,
            "required_skills": j.required_skills or [],
            "description": j.description,
            "rounds": rounds_out,
        },
        "interviews": interviews_out,
        "documents": docs,
        "history": [
            {
                "id": l.id,
                "action": l.action,
                "summary": l.summary,
                "actor_name": l.actor.full_name if l.actor else "System",
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ],
    }


@router.put("/{application_id}/profile")
def update_candidate_profile(
    application_id: int,
    payload: CandidateUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    app = db.query(JobApplication).filter(JobApplication.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    if app.assigned_hr_id is not None and app.assigned_hr_id != current_user.id:
        hr_name = app.assigned_hr.full_name if app.assigned_hr else "the assigned HR"
        raise HTTPException(status_code=403, detail=f"Only the assigned HR ({hr_name}) can edit this candidate profile.")

    cand = app.candidate
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(cand, k, v)
    log_activity(
        db, current_user.id, "candidate.updated", "candidate", cand.id,
        f"{current_user.full_name} updated {cand.full_name}'s profile",
    )
    db.commit()
    return {"message": "Candidate profile updated."}


@router.put("/{application_id}/assign")
def assign_candidate_hr(
    application_id: int,
    payload: AssignHRRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.hr_level not in (0, 1, 2):
        raise HTTPException(status_code=403, detail="Only managers and HR leadership can reassign candidates.")
    app = db.query(JobApplication).filter(JobApplication.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    target = db.query(User).filter(User.id == payload.assigned_hr_id, User.account_status == "active").first()
    if not target:
        raise HTTPException(status_code=404, detail="Target HR user not found or inactive.")

    app.assigned_hr_id = target.id
    create_notification(
        db, target.id, "candidate_assigned",
        f"Candidate Assigned: {app.candidate.full_name}",
        f"{current_user.full_name} assigned {app.candidate.full_name} ({app.job_position.title}) to you.",
        entity_type="application", entity_id=app.id,
        dedupe_key=f"reassign:{app.id}:{target.id}:{datetime.now(timezone.utc).strftime('%Y%m%d%H%M')}",
        send_email=True,
    )
    log_activity(
        db, current_user.id, "candidate.assigned", "application", app.id,
        f"{current_user.full_name} assigned {app.candidate.full_name} to {target.full_name}",
    )
    db.commit()
    return {"message": f"Candidate assigned to {target.full_name}."}


@router.put("/{application_id}/screening")
def update_screening_decision(
    application_id: int,
    payload: ScreeningDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    app = db.query(JobApplication).filter(JobApplication.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    if app.assigned_hr_id is not None and app.assigned_hr_id != current_user.id:
        hr_name = app.assigned_hr.full_name if app.assigned_hr else "the assigned HR"
        raise HTTPException(
            status_code=403,
            detail=f"Only the assigned HR ({hr_name}) can update screening for this candidate.",
        )

    # Prevent accidentally reverting a candidate backwards after interviews have started/passed!
    has_feedback = any(len(iv.feedbacks) > 0 for iv in app.interviews)
    if (app.unlocked_round_order >= 2 or has_feedback) and payload.decision in ("shortlisted", "hr_screening"):
        raise HTTPException(
            status_code=400,
            detail="Screening is already completed and interview rounds have progressed. Schedule or evaluate the next round instead.",
        )

    app.screening_status = payload.decision
    app.screening_notes = payload.notes
    app.screened_by_id = current_user.id
    app.screened_at = datetime.now(timezone.utc)

    if payload.decision == "shortlisted":
        if app.current_stage not in ("interview_in_progress", "final_hr_round", "selected"):
            app.current_stage = "shortlisted"
        if app.unlocked_round_order < 1:
            app.unlocked_round_order = 1
    elif payload.decision == "rejected":
        app.current_stage = "rejected"
        app.final_decision = "rejected"
        app.final_decision_at = datetime.now(timezone.utc)
    elif payload.decision == "on_hold":
        app.current_stage = "on_hold"
    else:
        app.current_stage = "hr_screening"

    log_activity(
        db, current_user.id, f"screening.{payload.decision}", "application", app.id,
        f"{current_user.full_name} marked {app.candidate.full_name} as {payload.decision.replace('_', ' ').title()}",
        details={"notes": payload.notes},
    )
    db.commit()
    return {
        "message": "Screening status updated.",
        "current_stage": app.current_stage,
        "unlocked_round_order": app.unlocked_round_order,
        "next_step": compute_next_step(app),
    }


@router.post("/{application_id}/documents")
async def upload_candidate_document(
    application_id: int,
    doc_type: str = Form("resume"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    app = db.query(JobApplication).filter(JobApplication.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    if not can_access_application(db, current_user, app.assigned_hr_id):
        raise HTTPException(status_code=403, detail="Access denied.")

    orig, stored, mime, size, text = await save_resume_upload(file)
    doc = CandidateDocument(
        candidate_id=app.candidate_id,
        doc_type=doc_type,
        original_filename=orig,
        stored_filename=stored,
        mime_type=mime,
        file_size=size,
        extracted_text=text,
        uploaded_by_id=current_user.id,
    )
    db.add(doc)
    log_activity(
        db, current_user.id, "document.uploaded", "candidate", app.candidate_id,
        f"{current_user.full_name} uploaded {orig} for {app.candidate.full_name}",
    )
    db.commit()
    db.refresh(doc)
    return {"id": doc.id, "original_filename": doc.original_filename, "has_extracted_text": bool(text)}


@router.get("/documents/{doc_id}/download")
def download_document(
    doc_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = db.query(CandidateDocument).filter(CandidateDocument.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    apps = db.query(JobApplication).filter(JobApplication.candidate_id == doc.candidate_id).all()
    if not any(
        can_access_application(db, current_user, a.assigned_hr_id)
        or any(iv.interviewer_id == current_user.id for iv in a.interviews)
        for a in apps
    ) and current_user.hr_level not in (0, 1):
        raise HTTPException(status_code=403, detail="Access denied to document.")

    file_path = settings.upload_path / doc.stored_filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Stored file not found on server.")
    return FileResponse(str(file_path), filename=doc.original_filename, media_type=doc.mime_type)


@router.put("/{application_id}/resume-analysis")
def save_edited_resume_analysis(
    application_id: int,
    payload: ResumeAnalysisSaveRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    app = db.query(JobApplication).filter(JobApplication.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    if not can_access_application(db, current_user, app.assigned_hr_id):
        raise HTTPException(status_code=403, detail="Access denied.")
    app.resume_analysis_json = payload.resume_analysis
    log_activity(
        db, current_user.id, "ai.resume_analysis_edited", "application", app.id,
        f"{current_user.full_name} reviewed and saved AI resume analysis for {app.candidate.full_name}",
    )
    db.commit()
    return {"message": "Resume analysis saved."}
