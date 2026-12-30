from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services.automation_service import (
    create_slot_selection_token,
    generate_ics_invite,
    run_auto_interview_kit,
    verify_slot_selection_token,
)

from app.core.deps import can_access_application, get_current_user, get_visible_hr_ids, require_levels
from app.database.session import get_db
from app.models import Interview, InterviewFeedback, InterviewRound, JobApplication, User
from app.schemas.schemas import (
    InterviewCancelRequest,
    InterviewFeedbackCreateRequest,
    InterviewRescheduleRequest,
    InterviewScheduleRequest,
)
from app.services.notification_service import create_notification
from app.services.workflow_service import get_sorted_rounds_for_job, log_activity

router = APIRouter(prefix="/api/interviews", tags=["Interviews"])


class ReassignInterviewerRequest(BaseModel):
    interviewer_id: int


class SlotLinkRequest(BaseModel):
    slots: List[datetime] = Field(..., min_length=1, max_length=6)


class SlotPickSubmitRequest(BaseModel):
    selected_slot: datetime


def serialize_interview(iv: Interview, feedback_map: dict, current_user_id: int) -> dict:
    fbs = feedback_map.get(iv.id, [])
    app = iv.application
    return {
        "id": iv.id,
        "application_id": iv.application_id,
        "candidate_id": iv.candidate_id,
        "candidate_name": iv.candidate.full_name if iv.candidate else None,
        "candidate_code": iv.candidate.candidate_code if iv.candidate else None,
        "job_title": app.job_position.title if app and app.job_position else None,
        "round_id": iv.round_id,
        "round_order": iv.round_order,
        "round_name": iv.round_name,
        "interviewer_id": iv.interviewer_id,
        "interviewer_name": iv.interviewer.full_name if iv.interviewer else "Unassigned",
        "can_edit": (iv.interviewer_id == current_user_id),
        "scheduled_at": iv.scheduled_at.isoformat() if iv.scheduled_at else None,
        "duration_minutes": iv.duration_minutes,
        "mode": iv.mode,
        "meeting_link": iv.meeting_link,
        "location": iv.location,
        "status": iv.status,
        "cancellation_reason": iv.cancellation_reason,
        "notes": iv.notes,
        "reschedule_count": iv.reschedule_count,
        "has_feedback": len(fbs) > 0,
        "feedbacks": fbs,
    }


@router.get("")
def list_interviews(
    view: str = Query(default="all", pattern="^(all|upcoming|completed|pending_feedback|cancelled)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    q = db.query(Interview).join(JobApplication)
    visible = get_visible_hr_ids(db, current_user)
    if visible is not None:
        q = q.filter(
            (Interview.interviewer_id.in_(visible))
            | (JobApplication.assigned_hr_id.in_(visible))
        )

    interviews = q.order_by(Interview.scheduled_at.desc()).all()
    iv_ids = [i.id for i in interviews]
    fb_map = {}
    if iv_ids:
        fbs = db.query(InterviewFeedback).filter(InterviewFeedback.interview_id.in_(iv_ids)).order_by(InterviewFeedback.submitted_at.desc()).all()
        for f in fbs:
            fb_map.setdefault(f.interview_id, []).append({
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
            })

    out = []
    for iv in interviews:
        sched = iv.scheduled_at if iv.scheduled_at.tzinfo else iv.scheduled_at.replace(tzinfo=timezone.utc)
        has_fb = iv.id in fb_map
        if view == "upcoming" and not (iv.status in ("scheduled", "rescheduled") and sched >= now):
            continue
        if view == "completed" and iv.status != "completed":
            continue
        if view == "pending_feedback" and not (iv.status in ("scheduled", "rescheduled", "completed") and sched <= now and not has_fb):
            continue
        if view == "cancelled" and iv.status != "cancelled":
            continue
        out.append(serialize_interview(iv, fb_map, current_user.id))
    return out


@router.post("/schedule")
def schedule_interview(
    payload: InterviewScheduleRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    app = db.query(JobApplication).filter(JobApplication.id == payload.application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    if not can_access_application(db, current_user, app.assigned_hr_id):
        raise HTTPException(status_code=403, detail="Access denied.")
    if app.current_stage == "rejected":
        raise HTTPException(status_code=400, detail="Cannot schedule interview for a rejected candidate.")
    if app.current_stage == "selected":
        raise HTTPException(status_code=400, detail="Candidate is already selected.")

    rounds = get_sorted_rounds_for_job(app.job_position)
    if not rounds:
        raise HTTPException(status_code=400, detail="No interview rounds configured for this job position.")

    passed_round_ids = {
        iv.round_id for iv in app.interviews
        if any(f.decision == "pass" for f in iv.feedbacks)
    }

    if payload.round_id:
        rd = db.query(InterviewRound).filter(InterviewRound.id == payload.round_id, InterviewRound.job_position_id == app.job_position_id).first()
        if not rd:
            raise HTTPException(status_code=404, detail="Interview round not found for this job position.")
    else:
        # Automatically pick the NEXT unpassed unlocked round!
        rd = next((r for r in rounds if r.id not in passed_round_ids and r.round_order <= app.unlocked_round_order), None)
        if not rd:
            raise HTTPException(status_code=400, detail="No pending unlocked interview round available to schedule.")

    if rd.id in passed_round_ids:
        next_rd = next((r for r in rounds if r.id not in passed_round_ids), None)
        hint = f" Please schedule '{next_rd.round_name}' instead." if next_rd else ""
        raise HTTPException(
            status_code=400,
            detail=f"'{rd.round_name}' is already PASSED.{hint}",
        )

    # Enforce strict workflow gating: next round unlocks ONLY after previous round decision
    if app.unlocked_round_order < rd.round_order:
        raise HTTPException(
            status_code=400,
            detail=f"Round '{rd.round_name}' is locked. Shortlist the candidate and pass the previous round first.",
        )

    interviewer = db.query(User).filter(User.id == payload.interviewer_id, User.account_status == "active").first()
    if not interviewer:
        raise HTTPException(status_code=404, detail="Selected interviewer not found or inactive.")

    iv = Interview(
        application_id=app.id,
        candidate_id=app.candidate_id,
        round_id=rd.id,
        round_order=rd.round_order,
        round_name=rd.round_name,
        interviewer_id=interviewer.id,
        scheduled_by_id=current_user.id,
        scheduled_at=payload.scheduled_at,
        duration_minutes=payload.duration_minutes or rd.duration_minutes,
        mode=payload.mode,
        meeting_link=payload.meeting_link,
        location=payload.location,
        notes=payload.notes,
        status="scheduled",
    )
    db.add(iv)
    app.current_stage = "final_hr_round" if rd.is_final else "interview_in_progress"
    db.flush()

    create_notification(
        db, interviewer.id, "interview_scheduled",
        f"Interview Assigned: {app.candidate.full_name} ({rd.round_name})",
        f"{rd.round_name} for {app.job_position.title} is assigned to you on {payload.scheduled_at.strftime('%d %b %Y, %I:%M %p')}. Only you can evaluate or update this round.",
        entity_type="interview", entity_id=iv.id,
        dedupe_key=f"iv_sched:{iv.id}",
        send_email=True,
    )
    log_activity(
        db, current_user.id, "interview.scheduled", "application", app.id,
        f"{current_user.full_name} scheduled {rd.round_name} for {app.candidate.full_name} and assigned interviewer {interviewer.full_name}",
    )
    db.commit()
    background_tasks.add_task(run_auto_interview_kit, app.id, rd.round_name)
    return {"message": f"{rd.round_name} scheduled and assigned to {interviewer.full_name}. AI Interview Kit is being prepared.", "interview_id": iv.id}


@router.put("/{interview_id}/reassign")
def reassign_interviewer(
    interview_id: int,
    payload: ReassignInterviewerRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1, 2])),
):
    iv = db.query(Interview).filter(Interview.id == interview_id).first()
    if not iv:
        raise HTTPException(status_code=404, detail="Interview not found.")
    if iv.feedbacks:
        raise HTTPException(status_code=400, detail="Cannot reassign an interview that already has submitted feedback.")
    new_int = db.query(User).filter(User.id == payload.interviewer_id, User.account_status == "active").first()
    if not new_int:
        raise HTTPException(status_code=404, detail="Interviewer not found or inactive.")
    old_name = iv.interviewer.full_name if iv.interviewer else "Unassigned"
    iv.interviewer_id = new_int.id
    create_notification(
        db, new_int.id, "interview_scheduled",
        f"Interview Assigned: {iv.candidate.full_name} ({iv.round_name})",
        f"{current_user.full_name} reassigned {iv.round_name} for {iv.candidate.full_name} to you.",
        entity_type="interview", entity_id=iv.id,
        dedupe_key=f"iv_reassign:{iv.id}:{new_int.id}:{datetime.now(timezone.utc).strftime('%Y%m%d%H%M')}",
    )
    log_activity(
        db, current_user.id, "interview.reassigned", "application", iv.application_id,
        f"{current_user.full_name} reassigned {iv.round_name} from {old_name} to {new_int.full_name}",
    )
    db.commit()
    return {"message": f"Interviewer changed to {new_int.full_name}."}


@router.put("/{interview_id}/reschedule")
def reschedule_interview(
    interview_id: int,
    payload: InterviewRescheduleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    iv = db.query(Interview).filter(Interview.id == interview_id).first()
    if not iv:
        raise HTTPException(status_code=404, detail="Interview not found.")
    if iv.status == "cancelled":
        raise HTTPException(status_code=400, detail="Cannot reschedule a cancelled interview.")
    # STRICT RBAC: Only the assigned interviewer can update/reschedule this interview
    if iv.interviewer_id != current_user.id:
        owner = iv.interviewer.full_name if iv.interviewer else "the assigned interviewer"
        raise HTTPException(
            status_code=403,
            detail=f"Only the assigned interviewer ({owner}) can reschedule or edit this interview.",
        )

    iv.scheduled_at = payload.scheduled_at
    if payload.duration_minutes:
        iv.duration_minutes = payload.duration_minutes
    if payload.mode:
        iv.mode = payload.mode
    if payload.meeting_link is not None:
        iv.meeting_link = payload.meeting_link
    if payload.location is not None:
        iv.location = payload.location
    if payload.notes is not None:
        iv.notes = payload.notes
    iv.status = "rescheduled"
    iv.reschedule_count += 1

    log_activity(
        db, current_user.id, "interview.rescheduled", "application", iv.application_id,
        f"{current_user.full_name} rescheduled {iv.round_name} for {iv.candidate.full_name}",
    )
    db.commit()
    return {"message": "Interview rescheduled."}


@router.put("/{interview_id}/cancel")
def cancel_interview(
    interview_id: int,
    payload: InterviewCancelRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    iv = db.query(Interview).filter(Interview.id == interview_id).first()
    if not iv:
        raise HTTPException(status_code=404, detail="Interview not found.")
    if iv.interviewer_id != current_user.id:
        owner = iv.interviewer.full_name if iv.interviewer else "the assigned interviewer"
        raise HTTPException(
            status_code=403,
            detail=f"Only the assigned interviewer ({owner}) can cancel this interview.",
        )

    iv.status = "cancelled"
    iv.cancellation_reason = payload.reason
    log_activity(
        db, current_user.id, "interview.cancelled", "application", iv.application_id,
        f"{current_user.full_name} cancelled {iv.round_name} for {iv.candidate.full_name}: {payload.reason}",
    )
    db.commit()
    return {"message": "Interview cancelled."}


@router.post("/{interview_id}/feedback")
def submit_feedback(
    interview_id: int,
    payload: InterviewFeedbackCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Store an immutable feedback record per round. STRICTLY only assigned interviewer can submit."""
    iv = db.query(Interview).filter(Interview.id == interview_id).first()
    if not iv:
        raise HTTPException(status_code=404, detail="Interview not found.")
    if iv.status == "cancelled":
        raise HTTPException(status_code=400, detail="Cannot submit feedback for a cancelled interview.")

    # STRICT RBAC: Only the assigned interviewer can evaluate/update this round!
    if iv.interviewer_id != current_user.id:
        owner = iv.interviewer.full_name if iv.interviewer else "the assigned interviewer"
        raise HTTPException(
            status_code=403,
            detail=f"Permission denied: Only the assigned interviewer ({owner}) can evaluate or update this interview round.",
        )

    app = iv.application
    fb = InterviewFeedback(
        interview_id=iv.id,
        application_id=app.id,
        candidate_id=app.candidate_id,
        round_id=iv.round_id,
        round_order=iv.round_order,
        round_name=iv.round_name,
        technical_knowledge=payload.technical_knowledge,
        communication=payload.communication,
        problem_solving=payload.problem_solving,
        relevant_experience=payload.relevant_experience,
        overall_rating=payload.overall_rating,
        notes=payload.notes,
        decision=payload.decision,
        ai_summary_json=payload.ai_summary_json,
        ai_approved=payload.ai_approved,
        submitted_by_id=current_user.id,
    )
    db.add(fb)
    iv.status = "completed"
    db.flush()

    rounds = get_sorted_rounds_for_job(app.job_position)
    current_rd = next((r for r in rounds if r.id == iv.round_id), None)
    next_rd = next((r for r in rounds if r.round_order > iv.round_order), None)

    if payload.decision == "pass":
        if (current_rd and current_rd.is_final) or not next_rd:
            app.current_stage = "selected"
            app.final_decision = "selected"
            app.final_decision_at = datetime.now(timezone.utc)
            notif_cat = "candidate_selected"
            notif_title = f"Candidate Selected: {app.candidate.full_name}"
            notif_msg = f"{app.candidate.full_name} passed {iv.round_name} and is now Selected for {app.job_position.title}!"
        else:
            app.unlocked_round_order = max(app.unlocked_round_order, next_rd.round_order)
            app.current_stage = "final_hr_round" if next_rd.is_final else "interview_in_progress"
            notif_cat = "round_passed"
            notif_title = f"Round Passed: {app.candidate.full_name}"
            notif_msg = f"{app.candidate.full_name} passed {iv.round_name}. Next unlocked: {next_rd.round_name}."

        if app.assigned_hr_id:
            create_notification(
                db, app.assigned_hr_id, notif_cat, notif_title, notif_msg,
                entity_type="application", entity_id=app.id,
                dedupe_key=f"fb_pass:{fb.id}",
                send_email=(notif_cat == "candidate_selected"),
            )
    elif payload.decision == "fail":
        app.current_stage = "rejected"
        app.final_decision = "rejected"
        app.final_decision_at = datetime.now(timezone.utc)
    else:
        app.current_stage = "on_hold"

    log_activity(
        db, current_user.id, f"interview.feedback_{payload.decision}", "application", app.id,
        f"{current_user.full_name} submitted {iv.round_name} feedback ({payload.decision.upper()}, {payload.overall_rating}/5) for {app.candidate.full_name}",
    )
    db.commit()
    return {
        "message": f"Feedback saved ({payload.decision.upper()}).",
        "feedback_id": fb.id,
        "current_stage": app.current_stage,
        "unlocked_round_order": app.unlocked_round_order,
    }


@router.get("/{interview_id}/calendar.ics")
def download_ics_calendar(
    interview_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    iv = db.query(Interview).filter(Interview.id == interview_id).first()
    if not iv:
        raise HTTPException(status_code=404, detail="Interview not found.")
    ics_bytes = generate_ics_invite(iv)
    return Response(
        content=ics_bytes,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="touchwood_interview_{iv.id}.ics"'},
    )


@router.post("/{interview_id}/slot-link")
def generate_slot_link(
    interview_id: int,
    payload: SlotLinkRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    iv = db.query(Interview).filter(Interview.id == interview_id).first()
    if not iv:
        raise HTTPException(status_code=404, detail="Interview not found.")
    slots_iso = [s.isoformat() for s in payload.slots]
    token = create_slot_selection_token(iv.id, slots_iso, expires_hours=72)
    base = get_settings().APP_BASE_URL.rstrip("/")
    url = f"{base}/schedule-slot.html?token={token}"
    return {"slot_url": url, "slots": slots_iso, "expires_hours": 72}


@router.get("/public-slot/{token}")
def get_public_slot_options(token: str, db: Session = Depends(get_db)):
    data = verify_slot_selection_token(token)
    if not data:
        raise HTTPException(status_code=400, detail="This self-scheduling link is invalid or expired.")
    iv = db.query(Interview).filter(Interview.id == data["interview_id"]).first()
    if not iv:
        raise HTTPException(status_code=404, detail="Interview record not found.")
    return {
        "candidate_name": iv.candidate.full_name if iv.candidate else "Candidate",
        "job_title": iv.application.job_position.title if iv.application and iv.application.job_position else "Position",
        "round_name": iv.round_name,
        "mode": iv.mode,
        "duration_minutes": iv.duration_minutes,
        "slots": data["slots"],
        "current_scheduled_at": iv.scheduled_at.isoformat() if iv.scheduled_at else None,
    }


@router.post("/public-slot/{token}")
def confirm_public_slot(token: str, payload: SlotPickSubmitRequest, db: Session = Depends(get_db)):
    data = verify_slot_selection_token(token)
    if not data:
        raise HTTPException(status_code=400, detail="This self-scheduling link is invalid or expired.")
    iv = db.query(Interview).filter(Interview.id == data["interview_id"]).first()
    if not iv:
        raise HTTPException(status_code=404, detail="Interview record not found.")
    iv.scheduled_at = payload.selected_slot
    iv.status = "rescheduled"
    iv.reschedule_count += 1
    if iv.interviewer_id:
        create_notification(
            db, iv.interviewer_id, "interview_rescheduled",
            f"Candidate Confirmed Slot: {iv.candidate.full_name}",
            f"{iv.candidate.full_name} selected {payload.selected_slot.strftime('%d %b %Y, %I:%M %p')} for {iv.round_name}.",
            entity_type="interview", entity_id=iv.id,
            dedupe_key=f"slot_pick:{iv.id}:{iv.reschedule_count}",
        )
    log_activity(
        db, None, "interview.self_scheduled", "application", iv.application_id,
        f"{iv.candidate.full_name} self-selected {payload.selected_slot.strftime('%d %b %Y, %I:%M %p')} for {iv.round_name}",
    )
    db.commit()
    return {"message": "Interview slot confirmed! Thank you — Touchwood World HR has been notified."}
