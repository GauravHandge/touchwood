import logging
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Optional
import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Interview, InterviewFeedback, Notification, User

logger = logging.getLogger("touchwood.notifications")
settings = get_settings()


def send_email_async_safe(to_email: str, subject: str, body_text: str) -> bool:
    """Send email via SMTP or Resend if configured. Never crashes the API if unconfigured."""
    provider = (settings.EMAIL_PROVIDER or "none").lower()
    if provider == "none" or not to_email:
        return False

    try:
        if provider == "resend" and settings.RESEND_API_KEY:
            resp = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"},
                json={
                    "from": settings.SMTP_FROM_EMAIL,
                    "to": [to_email],
                    "subject": subject,
                    "text": body_text,
                },
                timeout=10,
            )
            return resp.status_code in (200, 201, 202)

        if provider == "smtp" and settings.SMTP_HOST and settings.SMTP_USERNAME:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = settings.SMTP_FROM_EMAIL
            msg["To"] = to_email
            msg.set_content(body_text)
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
                if settings.SMTP_USE_TLS:
                    server.starttls()
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                server.send_message(msg)
            return True
    except Exception as exc:
        logger.warning("Email delivery skipped/failed (%s): %s", provider, exc)
    return False


def create_notification(
    db: Session,
    recipient_id: Optional[int],
    category: str,
    title: str,
    message: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    dedupe_key: Optional[str] = None,
    send_email: bool = False,
) -> Optional[Notification]:
    """Create a notification while preventing duplicates via dedupe_key."""
    if not recipient_id:
        return None
    if dedupe_key:
        existing = db.query(Notification).filter(Notification.dedupe_key == dedupe_key).first()
        if existing:
            return existing

    notif = Notification(
        recipient_id=recipient_id,
        category=category,
        title=title,
        message=message,
        entity_type=entity_type,
        entity_id=entity_id,
        dedupe_key=dedupe_key,
    )
    db.add(notif)
    db.flush()

    if send_email:
        recipient = db.query(User).filter(User.id == recipient_id).first()
        if recipient:
            send_email_async_safe(recipient.email, f"[Touchwood World RMS] {title}", message)

    return notif


def run_reminder_and_feedback_alerts(db: Session) -> dict:
    """Scan upcoming interviews (24h & 2h reminders) + overdue feedback (24h reminder, 48h manager escalation)."""
    now = datetime.now(timezone.utc)
    tomorrow = now + timedelta(hours=24)
    two_hours = now + timedelta(hours=2)

    reminders_created = 0
    pending_alerts_created = 0
    escalations_created = 0

    def _aware(dt):
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    upcoming = (
        db.query(Interview)
        .filter(
            Interview.status.in_(["scheduled", "rescheduled"]),
            Interview.scheduled_at >= now,
            Interview.scheduled_at <= tomorrow,
        )
        .all()
    )
    for iv in upcoming:
        cand_name = iv.candidate.full_name if iv.candidate else "Candidate"
        sched = _aware(iv.scheduled_at)
        window = "2h" if sched <= two_hours else "24h"
        key = f"interview_reminder:{iv.id}:{window}:{sched.strftime('%Y%m%d%H')}"
        existing = db.query(Notification).filter(Notification.dedupe_key == key).first()
        if not existing and iv.interviewer_id:
            create_notification(
                db,
                recipient_id=iv.interviewer_id,
                category="interview_reminder",
                title=f"{'Starting Soon' if window=='2h' else 'Upcoming'} Interview Reminder: {cand_name}",
                message=f"{iv.round_name} with {cand_name} is scheduled for {sched.strftime('%d %b %Y, %I:%M %p UTC')}.",
                entity_type="interview",
                entity_id=iv.id,
                dedupe_key=key,
                send_email=True,
            )
            iv.reminder_sent_at = now
            reminders_created += 1

    overdue = (
        db.query(Interview)
        .filter(
            Interview.status.in_(["scheduled", "rescheduled", "completed"]),
            Interview.scheduled_at < now,
        )
        .all()
    )
    for iv in overdue:
        has_fb = (
            db.query(InterviewFeedback.id)
            .filter(InterviewFeedback.interview_id == iv.id)
            .first()
        )
        if not has_fb and iv.interviewer_id:
            cand_name = iv.candidate.full_name if iv.candidate else "Candidate"
            sched = _aware(iv.scheduled_at)
            hours_overdue = (now - sched).total_seconds() / 3600.0

            key = f"pending_feedback:{iv.id}:{now.strftime('%Y%m%d')}"
            if not db.query(Notification).filter(Notification.dedupe_key == key).first():
                create_notification(
                    db,
                    recipient_id=iv.interviewer_id,
                    category="pending_feedback",
                    title=f"Pending Feedback: {cand_name}",
                    message=f"Please submit evaluation feedback for {iv.round_name} with {cand_name} to keep the pipeline moving.",
                    entity_type="interview",
                    entity_id=iv.id,
                    dedupe_key=key,
                    send_email=True,
                )
                pending_alerts_created += 1

            # 48-hour Escalation to Reporting Manager!
            if hours_overdue >= 48:
                interviewer = db.query(User).filter(User.id == iv.interviewer_id).first()
                mgr_id = interviewer.reporting_manager_id if interviewer else None
                if mgr_id:
                    esc_key = f"feedback_escalation:{iv.id}:{now.strftime('%Y%m%d')}"
                    if not db.query(Notification).filter(Notification.dedupe_key == esc_key).first():
                        create_notification(
                            db,
                            recipient_id=mgr_id,
                            category="pending_feedback",
                            title=f"Escalation (48h+): Pending Feedback for {cand_name}",
                            message=f"{iv.round_name} assigned to {interviewer.full_name} is {int(hours_overdue)}h overdue for feedback.",
                            entity_type="interview",
                            entity_id=iv.id,
                            dedupe_key=esc_key,
                            send_email=True,
                        )
                        escalations_created += 1

    db.commit()
    return {
        "reminders_created": reminders_created,
        "pending_feedback_alerts_created": pending_alerts_created,
        "escalations_created": escalations_created,
    }

