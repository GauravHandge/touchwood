from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import can_access_application, get_current_user, get_visible_hr_ids
from app.database.session import get_db
from app.models import Candidate, CandidateDocument, JobApplication, JobPosition, User
from app.schemas.schemas import (
    AssistantChatRequest,
    FeedbackAssistantRequest,
    JobMatchRequest,
    QuestionGeneratorRequest,
    ResumeAnalyzeRequest,
)
from pydantic import BaseModel, Field
from app.services.groq_service import (
    analyze_resume,
    generate_interview_questions,
    generate_job_description,
    generate_offer_letter_draft,
    generate_recruitment_insights,
    match_candidate_to_job,
    recruitment_assistant_chat,
    structure_interview_feedback,
)


class GenerateJDRequest(BaseModel):
    title: str = Field(..., min_length=2)
    department: str = Field(..., min_length=2)
    location: str = Field(..., min_length=2)
    experience_hint: str = ""


class OfferLetterRequest(BaseModel):
    application_id: int
    offered_salary: str = Field(..., min_length=2)
    joining_date: str = Field(..., min_length=2)
from app.services.report_service import compute_core_analytics
from app.services.resume_service import save_resume_upload
from app.services.workflow_service import log_activity

router = APIRouter(prefix="/api/ai", tags=["Groq AI"])
settings = get_settings()


@router.get("/status")
def ai_status(current_user: User = Depends(get_current_user)):
    return {
        "groq_configured": bool(settings.GROQ_API_KEY),
        "model": settings.GROQ_MODEL,
        "provider": "Groq API" if settings.GROQ_API_KEY else "Local structured fallback (add GROQ_API_KEY in backend/.env)",
    }


@router.post("/resume-analyze")
def api_analyze_resume(
    payload: ResumeAnalyzeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    text = (payload.resume_text or "").strip()
    hint = None
    app = None

    if payload.application_id:
        app = db.query(JobApplication).filter(JobApplication.id == payload.application_id).first()
        if not app:
            raise HTTPException(status_code=404, detail="Application not found.")
        if not can_access_application(db, current_user, app.assigned_hr_id):
            raise HTTPException(status_code=403, detail="Access denied.")
        cand = app.candidate
        hint = {"total_experience": cand.total_experience, "education": cand.education}
        if not text:
            doc = (
                db.query(CandidateDocument)
                .filter(CandidateDocument.candidate_id == cand.id, CandidateDocument.doc_type == "resume")
                .order_by(CandidateDocument.uploaded_at.desc())
                .first()
            )
            if doc and doc.extracted_text:
                text = doc.extracted_text
            else:
                text = (
                    f"Name: {cand.full_name}\nLocation: {cand.location}\n"
                    f"Total Experience: {cand.total_experience} years (Relevant: {cand.relevant_experience})\n"
                    f"Current Company: {cand.current_company or 'N/A'}\n"
                    f"Education: {cand.education or ''} - {cand.university or ''} ({cand.graduation_year or ''})\n"
                    f"Technical Skills: {', '.join(cand.technical_skills or [])}\n"
                    f"Professional Skills: {', '.join(cand.professional_skills or [])}\n"
                    f"Notes: {cand.notes or ''}"
                )

    result = analyze_resume(text, candidate_hint=hint)
    if app:
        app.resume_analysis_json = result
        log_activity(
            db, current_user.id, "ai.resume_analyzed", "application", app.id,
            f"{current_user.full_name} ran AI resume analysis for {app.candidate.full_name}",
        )
        db.commit()
    return result


@router.post("/resume-upload-analyze")
async def api_upload_and_analyze_resume(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    orig, _stored, _mime, _size, text = await save_resume_upload(file)
    result = analyze_resume(text)
    result["filename"] = orig
    result["extracted_text_preview"] = text[:1500]
    return result


@router.post("/job-match")
def api_job_match(
    payload: JobMatchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    app = db.query(JobApplication).filter(JobApplication.id == payload.application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    if not can_access_application(db, current_user, app.assigned_hr_id):
        raise HTTPException(status_code=403, detail="Access denied.")

    c = app.candidate
    j = app.job_position
    doc = (
        db.query(CandidateDocument)
        .filter(CandidateDocument.candidate_id == c.id, CandidateDocument.doc_type == "resume")
        .order_by(CandidateDocument.uploaded_at.desc())
        .first()
    )
    resume_text = doc.extracted_text if doc and doc.extracted_text else ""

    cand_data = {
        "full_name": c.full_name,
        "total_experience": c.total_experience,
        "relevant_experience": c.relevant_experience,
        "technical_skills": c.technical_skills or [],
        "professional_skills": c.professional_skills or [],
        "education": c.education,
        "current_company": c.current_company,
    }
    job_data = {
        "title": j.title,
        "department": j.department,
        "experience_min": j.experience_min,
        "experience_max": j.experience_max,
        "required_skills": j.required_skills or [],
        "description": payload.custom_job_description or j.description,
    }
    result = match_candidate_to_job(cand_data, job_data, resume_text)
    app.match_score = result.get("match_percentage")
    app.match_analysis_json = result
    log_activity(
        db, current_user.id, "ai.job_matched", "application", app.id,
        f"{current_user.full_name} ran AI job matching for {c.full_name} ({app.match_score}% match)",
    )
    db.commit()
    return result


@router.post("/interview-questions")
def api_generate_questions(
    payload: QuestionGeneratorRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    job_title = payload.job_title or "Role"
    skills = list(payload.skills or [])
    exp = payload.experience_years
    jd = ""
    app = None

    if payload.application_id:
        app = db.query(JobApplication).filter(JobApplication.id == payload.application_id).first()
        if not app:
            raise HTTPException(status_code=404, detail="Application not found.")
        if not can_access_application(db, current_user, app.assigned_hr_id):
            raise HTTPException(status_code=403, detail="Access denied.")
        job_title = app.job_position.title
        jd = app.job_position.description
        skills = list({*(app.job_position.required_skills or []), *(app.candidate.technical_skills or [])})
        exp = app.candidate.total_experience
    elif payload.job_position_id:
        job = db.query(JobPosition).filter(JobPosition.id == payload.job_position_id).first()
        if job:
            job_title = job.title
            jd = job.description
            skills = skills or (job.required_skills or [])

    result = generate_interview_questions(job_title, skills, exp, payload.round_name, jd)
    if app:
        app.ai_questions_json = result
        db.commit()
    return result


@router.post("/feedback-assistant")
def api_feedback_assistant(
    payload: FeedbackAssistantRequest,
    current_user: User = Depends(get_current_user),
):
    return structure_interview_feedback(
        notes=payload.interview_notes,
        candidate_name=payload.candidate_name or "Candidate",
        job_title=payload.job_title or "Position",
        round_name=payload.round_name or "Interview Round",
        scores=payload.scores,
    )


@router.get("/recruitment-insights")
def api_recruitment_insights(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    visible = get_visible_hr_ids(db, current_user)
    analytics = compute_core_analytics(db, visible_ids=visible)
    return generate_recruitment_insights(analytics)


@router.post("/assistant-chat")
def api_assistant_chat(
    payload: AssistantChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    visible = get_visible_hr_ids(db, current_user)
    analytics = compute_core_analytics(db, visible_ids=visible)

    # Full job board context so AI can match applicants against ANY job accurately
    jobs_q = db.query(JobPosition)
    if payload.context_job_id:
        jobs_q = jobs_q.filter(JobPosition.id == payload.context_job_id)
    jobs_list = jobs_q.order_by(JobPosition.created_at.desc()).limit(25).all()

    q = db.query(JobApplication)
    if visible is not None:
        q = q.filter(JobApplication.assigned_hr_id.in_(visible))

    if payload.context_application_id:
        app = db.query(JobApplication).filter(JobApplication.id == payload.context_application_id).first()
        if app and not can_access_application(db, current_user, app.assigned_hr_id):
            raise HTTPException(status_code=403, detail="Access denied to requested candidate context.")
        apps_sample = [app] if app else []
    elif payload.context_job_id:
        apps_sample = q.filter(JobApplication.job_position_id == payload.context_job_id).order_by(JobApplication.match_score.desc().nullslast()).limit(40).all()
    else:
        apps_sample = q.order_by(JobApplication.applied_at.desc()).limit(40).all()

    candidates_rich = []
    for a in apps_sample:
        c = a.candidate
        doc = (
            db.query(CandidateDocument)
            .filter(CandidateDocument.candidate_id == c.id, CandidateDocument.doc_type == "resume")
            .order_by(CandidateDocument.uploaded_at.desc())
            .first()
        )
        iv_summary = []
        for iv in sorted(a.interviews, key=lambda x: (x.round_order, x.scheduled_at)):
            fbs = [
                {
                    "decision": f.decision,
                    "overall_rating": f.overall_rating,
                    "technical": f.technical_knowledge,
                    "communication": f.communication,
                    "problem_solving": f.problem_solving,
                    "notes": (f.notes or "")[:240],
                    "evaluated_by": f.submitted_by.full_name if f.submitted_by else None,
                }
                for f in iv.feedbacks
            ]
            iv_summary.append({
                "round": iv.round_name,
                "status": iv.status,
                "interviewer": iv.interviewer.full_name if iv.interviewer else None,
                "scheduled_at": iv.scheduled_at.strftime("%Y-%m-%d %H:%M") if iv.scheduled_at else None,
                "feedback": fbs,
            })

        candidates_rich.append({
            "application_id": a.id,
            "code": c.candidate_code,
            "name": c.full_name,
            "job": a.job_position.title,
            "department": a.job_position.department,
            "location": c.location,
            "stage": a.current_stage,
            "screening_status": a.screening_status,
            "screening_notes": (a.screening_notes or "")[:200],
            "unlocked_round_order": a.unlocked_round_order,
            "assigned_hr": a.assigned_hr.full_name if a.assigned_hr else "Unassigned",
            "total_exp_yrs": c.total_experience,
            "relevant_exp_yrs": c.relevant_experience,
            "current_company": c.current_company,
            "notice_period": c.notice_period,
            "current_salary": c.current_salary,
            "expected_salary": c.expected_salary,
            "education": f"{c.education or ''} {c.university or ''} ({c.graduation_year or ''})".strip(),
            "match_score": a.match_score,
            "technical_skills": (c.technical_skills or [])[:15],
            "professional_skills": (c.professional_skills or [])[:8],
            "resume_excerpt": (doc.extracted_text or "")[:900] if doc else "",
            "interviews": iv_summary,
        })

    context = {
        "user_role": current_user.role.name if current_user.role else f"Level {current_user.hr_level}",
        "scope": "Organization-wide" if visible is None else "Authorized hierarchy scope only",
        "totals": analytics["totals"],
        "team_comparison": analytics["team_comparison"],
        "job_board_positions": [
            {
                "id": j.id,
                "code": j.code,
                "title": j.title,
                "department": j.department,
                "location": j.location,
                "status": j.status,
                "openings": j.openings,
                "experience_range": f"{j.experience_min}-{j.experience_max} yrs",
                "required_skills": j.required_skills or [],
                "description": (j.description or "")[:500],
            }
            for j in jobs_list
        ],
        "candidates_in_scope": candidates_rich,
    }
    return recruitment_assistant_chat(payload.message, context, payload.conversation_history)


@router.post("/generate-jd")
def api_generate_jd(
    payload: GenerateJDRequest,
    current_user: User = Depends(get_current_user),
):
    return generate_job_description(payload.title, payload.department, payload.location, payload.experience_hint)


@router.post("/offer-letter")
def api_offer_letter(
    payload: OfferLetterRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    app = db.query(JobApplication).filter(JobApplication.id == payload.application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    if not can_access_application(db, current_user, app.assigned_hr_id):
        raise HTTPException(status_code=403, detail="Access denied.")
    res = generate_offer_letter_draft(
        candidate_name=app.candidate.full_name,
        job_title=app.job_position.title,
        department=app.job_position.department,
        location=app.job_position.location,
        offered_salary=payload.offered_salary,
        joining_date=payload.joining_date,
        hr_name=current_user.full_name,
        hr_designation=current_user.designation,
    )
    log_activity(
        db, current_user.id, "ai.offer_letter_drafted", "application", app.id,
        f"{current_user.full_name} drafted an AI Offer Letter for {app.candidate.full_name}",
    )
    db.commit()
    return res

