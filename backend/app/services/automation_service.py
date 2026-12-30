"""Background automation service for Touchwood World RMS:
- Auto AI resume analysis & job match on candidate apply (via FastAPI BackgroundTasks)
- Auto AI Interview Kit (tailored questions) on interview schedule
- RFC-5545 .ics Calendar Invite generator
- WhatsApp quick-message link builder (India hospitality hiring friendly)
- APScheduler periodic runner (reminders + 24h/48h feedback escalations)
- Self-scheduling signed slot token helper (stateless JWT)
"""
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from app.core.security import create_access_token, decode_access_token
from app.database.session import SessionLocal
from app.models import CandidateDocument, Interview, JobApplication, User
from app.services.groq_service import (
    analyze_resume,
    generate_interview_questions,
    match_candidate_to_job,
)
from app.services.notification_service import run_reminder_and_feedback_alerts
from app.services.workflow_service import log_activity

logger = logging.getLogger("touchwood.automation")

_scheduler = None


def run_auto_ai_for_application(application_id: int) -> None:
    """Background task: parse resume, run AI resume analysis, and compute match score automatically."""
    db = SessionLocal()
    try:
        app = db.query(JobApplication).filter(JobApplication.id == application_id).first()
        if not app or not app.candidate or not app.job_position:
            return
        c = app.candidate
        j = app.job_position
        doc = (
            db.query(CandidateDocument)
            .filter(CandidateDocument.candidate_id == c.id, CandidateDocument.doc_type == "resume")
            .order_by(CandidateDocument.uploaded_at.desc())
            .first()
        )
        resume_text = (doc.extracted_text or "").strip() if doc else ""
        if not resume_text:
            resume_text = (
                f"Name: {c.full_name}\nLocation: {c.location}\n"
                f"Experience: {c.total_experience} yrs total ({c.relevant_experience} yrs relevant)\n"
                f"Company: {c.current_company or 'N/A'}\nEducation: {c.education or ''} {c.university or ''}\n"
                f"Technical Skills: {', '.join(c.technical_skills or [])}\n"
                f"Professional Skills: {', '.join(c.professional_skills or [])}"
            )

        analysis = analyze_resume(resume_text, candidate_hint={"total_experience": c.total_experience, "education": c.education})
        app.resume_analysis_json = analysis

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
            "description": j.description,
        }
        match = match_candidate_to_job(cand_data, job_data, resume_text)
        app.match_score = match.get("match_percentage")
        app.match_analysis_json = match

        log_activity(
            db, None, "automation.ai_auto_scored", "application", app.id,
            f"Auto-AI analyzed resume & scored {c.full_name} at {app.match_score}% for {j.title}",
        )
        db.commit()
        logger.info("Auto-AI complete for application #%s (match=%s%%)", app.id, app.match_score)
    except Exception as exc:
        logger.warning("Auto-AI failed for application #%s: %s", application_id, exc)
        db.rollback()
    finally:
        db.close()


def run_auto_interview_kit(application_id: int, round_name: str) -> None:
    """Background task: auto-generate tailored interview questions when an interview is scheduled."""
    db = SessionLocal()
    try:
        app = db.query(JobApplication).filter(JobApplication.id == application_id).first()
        if not app or not app.candidate or not app.job_position:
            return
        skills = list({*(app.job_position.required_skills or []), *(app.candidate.technical_skills or [])})
        qs = generate_interview_questions(
            app.job_position.title,
            skills,
            app.candidate.total_experience,
            round_name,
            app.job_position.description,
        )
        app.ai_questions_json = qs
        log_activity(
            db, None, "automation.interview_kit_ready", "application", app.id,
            f"Auto-prepared AI Interview Kit for {app.candidate.full_name} ({round_name})",
        )
        db.commit()
    except Exception as exc:
        logger.warning("Auto Interview Kit failed for app #%s: %s", application_id, exc)
        db.rollback()
    finally:
        db.close()


def generate_ics_invite(iv: Interview) -> bytes:
    """Generate a standards-compliant RFC-5545 .ics calendar invite."""
    start = iv.scheduled_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    else:
        start = start.astimezone(timezone.utc)
    end = start + timedelta(minutes=iv.duration_minutes or 45)
    fmt = "%Y%m%dT%H%M%SZ"

    cand_name = iv.candidate.full_name if iv.candidate else "Candidate"
    job_title = iv.application.job_position.title if iv.application and iv.application.job_position else "Position"
    int_name = iv.interviewer.full_name if iv.interviewer else "Touchwood World HR"
    loc = iv.meeting_link or iv.location or f"Touchwood World ({iv.mode})"
    desc = f"{iv.round_name} for {job_title}\\nCandidate: {cand_name}\\nInterviewer: {int_name}\\nMode: {iv.mode}"
    if iv.meeting_link:
        desc += f"\\nLink: {iv.meeting_link}"

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Touchwood World//Recruitment Management System//EN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:tw-interview-{iv.id}@touchwoodworld.com",
        f"DTSTAMP:{datetime.now(timezone.utc).strftime(fmt)}",
        f"DTSTART:{start.strftime(fmt)}",
        f"DTEND:{end.strftime(fmt)}",
        f"SUMMARY:Touchwood World Interview: {cand_name} - {iv.round_name}",
        f"DESCRIPTION:{desc}",
        f"LOCATION:{loc}",
        "STATUS:CONFIRMED",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def build_whatsapp_url(phone: str, message: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 10:
        digits = "91" + digits
    return f"https://wa.me/{digits}?text={quote(message)}"


def create_slot_selection_token(interview_id: int, slots_iso: List[str], expires_hours: int = 72) -> str:
    return create_access_token(
        {"purpose": "slot_pick", "interview_id": interview_id, "slots": slots_iso},
        expires_minutes=expires_hours * 60,
    )


def verify_slot_selection_token(token: str) -> Optional[Dict[str, Any]]:
    payload = decode_access_token(token)
    if not payload or payload.get("purpose") != "slot_pick":
        return None
    return payload


def _scheduled_job() -> None:
    db = SessionLocal()
    try:
        res = run_reminder_and_feedback_alerts(db)
        if res.get("reminders_created") or res.get("pending_feedback_alerts_created") or res.get("escalations_created"):
            logger.info("Scheduled scan results: %s", res)
    except Exception as exc:
        logger.warning("Scheduled automation scan error: %s", exc)
    finally:
        db.close()


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        _scheduler = BackgroundScheduler(timezone="UTC")
        _scheduler.add_job(_scheduled_job, "interval", minutes=30, id="tw_reminder_escalation_scan", replace_existing=True)
        _scheduler.start()
        logger.info("APScheduler started (30-min interview reminder & 24h/48h escalation scan).")
    except Exception as exc:
        logger.warning("APScheduler unavailable: %s", exc)


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown(wait=False)
        except Exception:
            pass
        _scheduler = None

