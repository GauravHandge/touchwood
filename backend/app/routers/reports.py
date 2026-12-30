from datetime import datetime
from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_visible_hr_ids, require_levels
from app.database.session import get_db
from app.models import User
from app.services.report_service import (
    build_export_rows,
    compute_core_analytics,
    export_csv_bytes,
    export_excel_bytes,
    get_pending_feedback_interviews,
)

router = APIRouter(prefix="/api/reports", tags=["Reports & Analytics"])


@router.get("/analytics")
def get_analytics(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    visible = get_visible_hr_ids(db, current_user)
    analytics = compute_core_analytics(db, visible_ids=visible)
    pending_ivs = get_pending_feedback_interviews(db, visible_ids=visible)
    analytics["pending_feedback_list"] = [
        {
            "interview_id": i.id,
            "application_id": i.application_id,
            "candidate_name": i.candidate.full_name if i.candidate else "",
            "job_title": i.application.job_position.title if i.application and i.application.job_position else "",
            "round_name": i.round_name,
            "interviewer_name": i.interviewer.full_name if i.interviewer else "",
            "scheduled_at": i.scheduled_at.isoformat() if i.scheduled_at else None,
        }
        for i in pending_ivs[:25]
    ]
    return analytics


@router.get("/export/csv")
def export_csv(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1, 2])),
):
    visible = get_visible_hr_ids(db, current_user)
    rows = build_export_rows(db, visible_ids=visible)
    data = export_csv_bytes(rows)
    fname = f"touchwood_recruitment_report_{datetime.utcnow().strftime('%Y%m%d')}.csv"
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/export/excel")
def export_excel(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_levels([0, 1, 2])),
):
    visible = get_visible_hr_ids(db, current_user)
    rows = build_export_rows(db, visible_ids=visible)
    analytics = compute_core_analytics(db, visible_ids=visible)
    data = export_excel_bytes(rows, analytics)
    fname = f"touchwood_recruitment_report_{datetime.utcnow().strftime('%Y%m%d')}.xlsx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )

