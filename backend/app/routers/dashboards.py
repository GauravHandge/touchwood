from datetime import datetime, timezone
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_subordinate_ids, require_levels
from app.database.session import get_db
from app.models import (
    ActivityLog,
    ApprovalRequest,
    Interview,
    JobApplication,
    User,
)
from app.services.hierarchy_service import serialize_user
from app.services.report_service import (
    compute_core_analytics,
    compute_team_performance_sections,
    get_pending_feedback_interviews,
)

router = APIRouter(prefix="/api/dashboards", tags=["Dashboards"])


def _serialize_recent_activities(db: Session, visible_ids=None, limit: int = 12):
    q = db.query(ActivityLog)
    if visible_ids is not None:
        q = q.filter(ActivityLog.actor_id.in_(visible_ids))
    logs = q.order_by(ActivityLog.created_at.desc()).limit(limit).all()
    return [
        {
            "id": l.id,
            "action": l.action,
            "summary": l.summary,
            "actor_name": l.actor.full_name if l.actor else "System",
            "created_at": l.created_at.isoformat() if l.created_at else None,
        }
        for l in logs
    ]


def _serialize_upcoming(db: Session, visible_ids=None, limit: int = 8):
    now = datetime.now(timezone.utc)
    q = db.query(Interview).filter(
        Interview.status.in_(["scheduled", "rescheduled"]),
        Interview.scheduled_at >= now,
    )
    if visible_ids is not None:
        q = q.filter(Interview.interviewer_id.in_(visible_ids))
    ivs = q.order_by(Interview.scheduled_at.asc()).limit(limit).all()
    return [
        {
            "id": i.id,
            "application_id": i.application_id,
            "candidate_name": i.candidate.full_name if i.candidate else "",
            "job_title": i.application.job_position.title if i.application and i.application.job_position else "",
            "round_name": i.round_name,
            "interviewer_name": i.interviewer.full_name if i.interviewer else "",
            "scheduled_at": i.scheduled_at.isoformat() if i.scheduled_at else None,
            "mode": i.mode,
            "meeting_link": i.meeting_link,
        }
        for i in ivs
    ]


@router.get("/executive")
def executive_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scope = [current_user.id]
    analytics = compute_core_analytics(db, visible_ids=scope)
    my_apps = (
        db.query(JobApplication)
        .filter(JobApplication.assigned_hr_id == current_user.id)
        .order_by(JobApplication.updated_at.desc())
        .limit(8)
        .all()
    )
    return {
        "role": "HR Executive",
        "kpis": analytics["totals"],
        "stage_distribution": analytics["stage_distribution"],
        "funnel": analytics["funnel"],
        "monthly_trends": analytics["monthly_trends"],
        "department_stats": analytics["department_stats"],
        "location_stats": analytics["location_stats"],
        "my_candidates": [
            {
                "application_id": a.id,
                "full_name": a.candidate.full_name,
                "job_title": a.job_position.title,
                "current_stage": a.current_stage,
                "match_score": a.match_score,
                "applied_at": a.applied_at.isoformat() if a.applied_at else None,
            }
            for a in my_apps
        ],
        "upcoming_interviews": _serialize_upcoming(db, scope),
        "pending_feedback_items": [
            {
                "id": iv.id,
                "application_id": iv.application_id,
                "candidate_name": iv.candidate.full_name if iv.candidate else "",
                "round_name": iv.round_name,
                "scheduled_at": iv.scheduled_at.isoformat() if iv.scheduled_at else None,
            }
            for iv in get_pending_feedback_interviews(db, scope)[:8]
        ],
        "recent_activities": _serialize_recent_activities(db, scope),
    }


@router.get("/team-performance")
def team_performance(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1, 2])),
):
    """Strict hierarchy-scoped section-wise team work & performance."""
    return {"sections": compute_team_performance_sections(db, current_user)}


@router.get("/manager")
def manager_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1, 2])),
):
    scope = get_subordinate_ids(db, current_user.id, include_self=True) if current_user.hr_level == 2 else None
    analytics = compute_core_analytics(db, visible_ids=scope)

    team_q = db.query(User).filter(User.hr_level == 3, User.account_status == "active")
    if current_user.hr_level == 2:
        team_q = team_q.filter(User.id.in_(scope))
    team_members = [serialize_user(u) for u in team_q.order_by(User.full_name.asc()).all()]

    pending_approvals_q = db.query(ApprovalRequest).filter(ApprovalRequest.status == "pending")
    if current_user.hr_level == 2:
        pending_approvals_q = pending_approvals_q.filter(
            (ApprovalRequest.approver_id == current_user.id)
            | (ApprovalRequest.requested_manager_id == current_user.id)
        )
    pending_approvals = [
        {
            "id": r.id,
            "user": serialize_user(r.user),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in pending_approvals_q.all()
    ]

    return {
        "role": "Senior HR Manager",
        "kpis": {
            **analytics["totals"],
            "team_members_count": len(team_members),
            "pending_approvals_count": len(pending_approvals),
        },
        "team_members": team_members,
        "hr_workload": analytics["hr_workload"],
        "performance_sections": compute_team_performance_sections(db, current_user),
        "stage_distribution": analytics["stage_distribution"],
        "funnel": analytics["funnel"],
        "monthly_trends": analytics["monthly_trends"],
        "department_stats": analytics["department_stats"],
        "location_stats": analytics["location_stats"],
        "pending_approvals": pending_approvals,
        "upcoming_interviews": _serialize_upcoming(db, scope),
        "recent_activities": _serialize_recent_activities(db, scope),
    }


@router.get("/head")
def hr_head_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1])),
):
    analytics = compute_core_analytics(db, visible_ids=None)
    managers_count = db.query(User).filter(User.hr_level == 2, User.account_status == "active").count()
    execs_count = db.query(User).filter(User.hr_level == 3, User.account_status == "active").count()
    pending_approvals = db.query(ApprovalRequest).filter(ApprovalRequest.status == "pending").count()

    bottlenecks = []
    if analytics["totals"]["pending_feedback"] > 0:
        bottlenecks.append({
            "type": "Pending Feedback",
            "count": analytics["totals"]["pending_feedback"],
            "severity": "high",
            "detail": "Past interviews awaiting interviewer decision & feedback.",
        })
    if analytics["totals"]["awaiting_screening"] > 0:
        bottlenecks.append({
            "type": "Screening Queue",
            "count": analytics["totals"]["awaiting_screening"],
            "severity": "medium",
            "detail": "Candidates waiting for initial HR screening decision.",
        })
    if pending_approvals > 0:
        bottlenecks.append({
            "type": "Account Approvals",
            "count": pending_approvals,
            "severity": "medium",
            "detail": "New HR registrations awaiting approval.",
        })

    non_ceo_ids = [u.id for u in db.query(User.id).filter(User.hr_level >= 1).all()]

    return {
        "role": "HR Head",
        "kpis": {
            **analytics["totals"],
            "managers_count": managers_count,
            "executives_count": execs_count,
            "pending_approvals": pending_approvals,
        },
        "team_comparison": analytics["team_comparison"],
        "hr_workload": analytics["hr_workload"],
        "performance_sections": compute_team_performance_sections(db, current_user),
        "funnel": analytics["funnel"],
        "monthly_trends": analytics["monthly_trends"],
        "department_stats": analytics["department_stats"],
        "location_stats": analytics["location_stats"],
        "bottlenecks": bottlenecks,
        "recent_activities": _serialize_recent_activities(db, non_ceo_ids, limit=15),
    }


@router.get("/ceo")
def ceo_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0])),
):
    analytics = compute_core_analytics(db, visible_ids=None)
    return {
        "role": "CEO",
        "kpis": analytics["totals"],
        "monthly_trends": analytics["monthly_trends"],
        "job_stats": analytics["job_stats"],
        "department_stats": analytics["department_stats"],
        "location_stats": analytics["location_stats"],
        "team_comparison": analytics["team_comparison"],
        "performance_sections": compute_team_performance_sections(db, current_user),
        "funnel": analytics["funnel"],
        "stage_distribution": analytics["stage_distribution"],
        "recent_activities": _serialize_recent_activities(db, None, limit=15),
    }

