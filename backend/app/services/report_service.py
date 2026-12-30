import csv
import io
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_subordinate_ids
from app.models import (
    ActivityLog,
    ApprovalRequest,
    Candidate,
    Interview,
    InterviewFeedback,
    JobApplication,
    JobPosition,
    User,
)


def _apply_scope(query, model_col, visible_ids: Optional[List[int]]):
    if visible_ids is None:
        return query
    return query.filter(model_col.in_(visible_ids))


def get_pending_feedback_interviews(db: Session, visible_ids: Optional[List[int]] = None) -> List[Interview]:
    now = datetime.now(timezone.utc)
    q = db.query(Interview).filter(
        Interview.status.in_(["scheduled", "rescheduled", "completed"]),
        Interview.scheduled_at <= now,
    )
    if visible_ids is not None:
        q = q.filter(Interview.interviewer_id.in_(visible_ids))
    candidates = q.order_by(Interview.scheduled_at.asc()).all()

    feedback_iv_ids = {row[0] for row in db.query(InterviewFeedback.interview_id).all()}
    return [iv for iv in candidates if iv.id not in feedback_iv_ids]


def compute_core_analytics(db: Session, visible_ids: Optional[List[int]] = None) -> Dict[str, Any]:
    now = datetime.now(timezone.utc)
    app_q = _apply_scope(db.query(JobApplication), JobApplication.assigned_hr_id, visible_ids)
    apps = app_q.all()

    total_apps = len(apps)
    stage_counts: Dict[str, int] = defaultdict(int)
    for a in apps:
        stage_counts[a.current_stage] += 1

    app_ids = [a.id for a in apps]
    iv_q = db.query(Interview)
    if app_ids:
        iv_q = iv_q.filter(Interview.application_id.in_(app_ids))
    elif visible_ids is not None:
        iv_q = iv_q.filter(Interview.id == -1)
    interviews = iv_q.all()

    total_interviews = len([i for i in interviews if i.status != "cancelled"])
    completed_interviews = len([i for i in interviews if i.status == "completed"])
    upcoming_interviews = len(
        [i for i in interviews if i.status in ("scheduled", "rescheduled") and (i.scheduled_at.replace(tzinfo=timezone.utc) if i.scheduled_at.tzinfo is None else i.scheduled_at) >= now]
    )

    feedback_iv_ids = {r[0] for r in db.query(InterviewFeedback.interview_id).all()}
    pending_feedback = len(
        [
            i for i in interviews
            if i.status in ("scheduled", "rescheduled", "completed")
            and (i.scheduled_at.replace(tzinfo=timezone.utc) if i.scheduled_at.tzinfo is None else i.scheduled_at) <= now
            and i.id not in feedback_iv_ids
        ]
    )

    selected = stage_counts["selected"]
    rejected = stage_counts["rejected"]
    on_hold = stage_counts["on_hold"]
    shortlisted = stage_counts["shortlisted"] + stage_counts["interview_in_progress"] + stage_counts["final_hr_round"] + selected
    awaiting_screening = stage_counts["application_submitted"] + stage_counts["hr_screening"]

    interviewed_apps = len({i.application_id for i in interviews if i.status != "cancelled"})
    interview_conv = round((interviewed_apps / total_apps * 100.0), 1) if total_apps else 0.0
    selection_conv = round((selected / total_apps * 100.0), 1) if total_apps else 0.0

    # Funnel
    funnel = [
        {"stage": "Applications", "count": total_apps},
        {"stage": "Shortlisted", "count": shortlisted},
        {"stage": "Interviewed", "count": interviewed_apps},
        {"stage": "Final Round", "count": stage_counts["final_hr_round"] + selected},
        {"stage": "Selected", "count": selected},
    ]

    # Monthly trend (applications, interviews, selected, rejected)
    monthly_map: Dict[str, Dict[str, int]] = defaultdict(
        lambda: {"applications": 0, "interviews": 0, "selected": 0, "rejected": 0}
    )
    for a in apps:
        dt = a.applied_at or now
        key = dt.strftime("%Y-%m")
        monthly_map[key]["applications"] += 1
        if a.current_stage == "selected":
            monthly_map[key]["selected"] += 1
        elif a.current_stage == "rejected":
            monthly_map[key]["rejected"] += 1
    for iv in interviews:
        if iv.status == "cancelled":
            continue
        dt = iv.scheduled_at or now
        key = dt.strftime("%Y-%m")
        monthly_map[key]["interviews"] += 1

    monthly_trends = [
        {"month": m, **vals} for m, vals in sorted(monthly_map.items())
    ]

    # Department-wise & Location-wise stats (real DB counts)
    dept_map: Dict[str, Dict[str, int]] = defaultdict(lambda: {"applications": 0, "selected": 0, "openings": 0})
    loc_map: Dict[str, Dict[str, Any]] = {}
    jobs = db.query(JobPosition).all()
    for j in jobs:
        dept_map[j.department]["openings"] += j.openings
        loc_row = loc_map.setdefault(j.location, {
            "location": j.location,
            "openings": 0,
            "applicants": 0,
            "in_process": 0,
            "selected": 0,
        })
        loc_row["openings"] += j.openings

    job_map: Dict[int, Dict[str, Any]] = {
        j.id: {
            "job_id": j.id,
            "title": j.title,
            "department": j.department,
            "location": j.location,
            "status": j.status,
            "openings": j.openings,
            "applications": 0,
            "in_interview": 0,
            "selected": 0,
            "rejected": 0,
            "on_hold": 0,
        }
        for j in jobs
    }
    for a in apps:
        if a.job_position_id in job_map:
            row = job_map[a.job_position_id]
            row["applications"] += 1
            dept_map[row["department"]]["applications"] += 1
            loc_row = loc_map[row["location"]]
            loc_row["applicants"] += 1
            if a.current_stage in ("interview_in_progress", "final_hr_round"):
                row["in_interview"] += 1
                loc_row["in_process"] += 1
            elif a.current_stage in ("application_submitted", "hr_screening", "shortlisted", "on_hold"):
                loc_row["in_process"] += 1
            elif a.current_stage == "selected":
                row["selected"] += 1
                dept_map[row["department"]]["selected"] += 1
                loc_row["selected"] += 1
            elif a.current_stage == "rejected":
                row["rejected"] += 1
            elif a.current_stage == "on_hold":
                row["on_hold"] += 1

    department_stats = [
        {"department": k, **v} for k, v in sorted(dept_map.items(), key=lambda kv: kv[1]["applications"], reverse=True)
    ]
    location_stats = sorted(loc_map.values(), key=lambda x: x["applicants"], reverse=True)

    # HR-wise workload
    hr_users_q = db.query(User).filter(User.account_status == "active", User.hr_level.in_([2, 3]))
    if visible_ids is not None:
        hr_users_q = hr_users_q.filter(User.id.in_(visible_ids))
    hr_users = hr_users_q.order_by(User.hr_level.asc(), User.full_name.asc()).all()

    hr_workload = []
    for u in hr_users:
        u_apps = [a for a in apps if a.assigned_hr_id == u.id]
        u_active = len([a for a in u_apps if a.current_stage not in ("selected", "rejected")])
        u_sel = len([a for a in u_apps if a.current_stage == "selected"])
        u_rej = len([a for a in u_apps if a.current_stage == "rejected"])
        u_iv = len([i for i in interviews if i.interviewer_id == u.id and i.status != "cancelled"])
        hr_workload.append({
            "user_id": u.id,
            "name": u.full_name,
            "designation": u.designation,
            "hr_level": u.hr_level,
            "total_candidates": len(u_apps),
            "active_pipeline": u_active,
            "interviews": u_iv,
            "selected": u_sel,
            "rejected": u_rej,
        })

    # Team comparison (grouped by Senior HR Manager, Level 2)
    managers = db.query(User).filter(User.hr_level == 2, User.account_status == "active").order_by(User.full_name.asc()).all()
    team_comparison = []
    for mgr in managers:
        if visible_ids is not None and mgr.id not in visible_ids:
            continue
        team_ids = get_subordinate_ids(db, mgr.id, include_self=True)
        t_apps = [a for a in apps if a.assigned_hr_id in team_ids]
        t_sel = len([a for a in t_apps if a.current_stage == "selected"])
        t_rej = len([a for a in t_apps if a.current_stage == "rejected"])
        t_iv_done = len([i for i in interviews if i.interviewer_id in team_ids and i.status == "completed"])
        t_pend_fb = len(
            [
                i for i in interviews
                if i.interviewer_id in team_ids
                and i.status in ("scheduled", "rescheduled", "completed")
                and (i.scheduled_at.replace(tzinfo=timezone.utc) if i.scheduled_at.tzinfo is None else i.scheduled_at) <= now
                and i.id not in feedback_iv_ids
            ]
        )
        team_comparison.append({
            "manager_id": mgr.id,
            "manager_name": mgr.full_name,
            "team_size": max(0, len(team_ids) - 1),
            "total_candidates": len(t_apps),
            "interviews_completed": t_iv_done,
            "selected": t_sel,
            "rejected": t_rej,
            "pending_feedback": t_pend_fb,
            "conversion_pct": round((t_sel / len(t_apps) * 100.0), 1) if t_apps else 0.0,
        })

    return {
        "totals": {
            "total_applications": total_apps,
            "total_candidates": len({a.candidate_id for a in apps}),
            "awaiting_screening": awaiting_screening,
            "shortlisted": shortlisted,
            "in_interview": stage_counts["interview_in_progress"] + stage_counts["final_hr_round"],
            "selected": selected,
            "rejected": rejected,
            "on_hold": on_hold,
            "total_interviews": total_interviews,
            "completed_interviews": completed_interviews,
            "upcoming_interviews": upcoming_interviews,
            "pending_feedback": pending_feedback,
            "interview_conversion_pct": interview_conv,
            "selection_conversion_pct": selection_conv,
        },
        "stage_distribution": [{"stage": k, "count": v} for k, v in stage_counts.items()],
        "funnel": funnel,
        "monthly_trends": monthly_trends,
        "job_stats": sorted(job_map.values(), key=lambda x: x["applications"], reverse=True),
        "department_stats": department_stats,
        "location_stats": location_stats,
        "hr_workload": hr_workload,
        "team_comparison": team_comparison,
    }


def build_export_rows(db: Session, visible_ids: Optional[List[int]] = None) -> List[Dict[str, Any]]:
    q = db.query(JobApplication)
    if visible_ids is not None:
        q = q.filter(JobApplication.assigned_hr_id.in_(visible_ids))
    apps = q.order_by(JobApplication.applied_at.desc()).all()
    rows = []
    for a in apps:
        c = a.candidate
        j = a.job_position
        hr = a.assigned_hr
        rows.append({
            "Candidate Code": c.candidate_code if c else "",
            "Full Name": c.full_name if c else "",
            "Email": c.email if c else "",
            "Phone": c.phone if c else "",
            "Location": c.location if c else "",
            "Job Position": j.title if j else "",
            "Department": j.department if j else "",
            "Stage": a.current_stage,
            "Screening Status": a.screening_status,
            "Total Exp (yrs)": c.total_experience if c else 0,
            "Relevant Exp (yrs)": c.relevant_experience if c else 0,
            "Notice Period": c.notice_period if c else "",
            "Current Company": c.current_company if c else "",
            "AI Match Score (%)": a.match_score if a.match_score is not None else "",
            "Assigned HR": hr.full_name if hr else "Unassigned",
            "Applied Date": a.applied_at.strftime("%Y-%m-%d") if a.applied_at else "",
            "Final Decision": a.final_decision,
        })
    return rows


def export_csv_bytes(rows: List[Dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    if not rows:
        buf.write("Candidate Code,Full Name,Email,Job Position,Stage\n")
        return buf.getvalue().encode("utf-8-sig")
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def export_excel_bytes(rows: List[Dict[str, Any]], analytics: Dict[str, Any]) -> bytes:
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Candidates Report"
    header_fill = PatternFill(start_color="1E1B4B", end_color="1E1B4B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    if rows:
        headers = list(rows[0].keys())
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
        for r in rows:
            ws.append(list(r.values()))
        for col in ws.columns:
            max_len = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 12), 40)
    else:
        ws.append(["No candidate records found in current scope."])

    ws2 = wb.create_sheet("Summary KPIs")
    ws2.append(["Metric", "Value"])
    ws2.cell(row=1, column=1).fill = header_fill
    ws2.cell(row=1, column=2).fill = header_fill
    ws2.cell(row=1, column=1).font = header_font
    ws2.cell(row=1, column=2).font = header_font
    for k, v in analytics.get("totals", {}).items():
        ws2.append([k.replace("_", " ").title(), v])
    ws2.column_dimensions["A"].width = 32
    ws2.column_dimensions["B"].width = 18

    ws3 = wb.create_sheet("Job-Wise Stats")
    j_headers = ["Job Title", "Department", "Status", "Openings", "Applications", "In Interview", "Selected", "Rejected", "On Hold"]
    ws3.append(j_headers)
    for col_idx in range(1, len(j_headers) + 1):
        cell = ws3.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
    for j in analytics.get("job_stats", []):
        ws3.append([
            j["title"], j["department"], j["status"], j["openings"],
            j["applications"], j["in_interview"], j["selected"], j["rejected"], j["on_hold"]
        ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_member_performance_row(
    u: User,
    all_apps: List[JobApplication],
    all_interviews: List[Interview],
    all_feedbacks: List[InterviewFeedback],
    feedback_iv_ids: set,
    logs_by_actor: Dict[int, List[ActivityLog]],
    now: datetime,
) -> Dict[str, Any]:
    """Compute exact work/activity metrics for a single HR user from verified DB rows."""
    assigned_apps = [a for a in all_apps if a.assigned_hr_id == u.id]
    screened = len([a for a in all_apps if a.screened_by_id == u.id])
    selected = len([a for a in assigned_apps if a.current_stage == "selected"])
    rejected = len([a for a in assigned_apps if a.current_stage == "rejected"])
    on_hold = len([a for a in assigned_apps if a.current_stage == "on_hold"])
    active_pipeline = len([a for a in assigned_apps if a.current_stage not in ("selected", "rejected")])

    my_ivs = [i for i in all_interviews if i.interviewer_id == u.id and i.status != "cancelled"]
    ivs_completed = len([i for i in my_ivs if i.status == "completed"])
    ivs_not_taken = len([i for i in my_ivs if i.status in ("scheduled", "rescheduled")])
    pending_fb = len([
        i for i in my_ivs
        if i.status in ("scheduled", "rescheduled", "completed")
        and (i.scheduled_at.replace(tzinfo=timezone.utc) if i.scheduled_at.tzinfo is None else i.scheduled_at) <= now
        and i.id not in feedback_iv_ids
    ])
    my_fbs = [f for f in all_feedbacks if f.submitted_by_id == u.id]
    fb_pass = len([f for f in my_fbs if f.decision == "pass"])
    fb_fail = len([f for f in my_fbs if f.decision == "fail"])
    fb_hold = len([f for f in my_fbs if f.decision == "hold"])

    # Also count candidates where this HR gave the final decision via feedback
    total_decided = selected + rejected + fb_pass + fb_fail
    conv_pct = round((selected / len(assigned_apps) * 100.0), 1) if assigned_apps else 0.0

    recent_actions = [
        {
            "summary": l.summary,
            "action": l.action,
            "created_at": l.created_at.isoformat() if l.created_at else None,
        }
        for l in logs_by_actor.get(u.id, [])[:3]
    ]

    return {
        "user_id": u.id,
        "full_name": u.full_name,
        "employee_id": u.employee_id,
        "email": u.email,
        "designation": u.designation,
        "hr_level": u.hr_level,
        "role_name": u.role.name if u.role else f"Level {u.hr_level}",
        "avatar_initials": u.avatar_initials or "".join(p[0] for p in u.full_name.split()[:2]).upper(),
        "reporting_manager_id": u.reporting_manager_id,
        "reporting_manager_name": u.reporting_manager.full_name if u.reporting_manager else None,
        "assigned_candidates": len(assigned_apps),
        "active_pipeline": active_pipeline,
        "screened": screened,
        "interviews_assigned": len(my_ivs),
        "interviews_taken": ivs_completed,
        "interviews_pending": ivs_not_taken,
        "pending_feedback": pending_fb,
        "feedbacks_passed": fb_pass,
        "feedbacks_failed": fb_fail,
        "feedbacks_hold": fb_hold,
        "selected": selected,
        "rejected": rejected,
        "on_hold": on_hold,
        "conversion_pct": conv_pct,
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
        "recent_actions": recent_actions,
    }


def compute_team_performance_sections(db: Session, current_user: User) -> List[Dict[str, Any]]:
    """
    Strictly enforce hierarchy visibility for Team Work & Performance:
    - Level 0 (CEO): Sees ALL sections (HR Head + every Senior HR Manager team + their HR Executives).
    - Level 1 (HR Head): Sees everyone EXCEPT CEO (HR Head + all Senior HR Managers + all HR Executives).
    - Level 2 (Senior HR Manager): Sees ONLY their own team members (direct/indirect subordinates).
      Does NOT see CEO, HR Head, OR any peer Senior HR Manager / other manager's team!
    - Level 3 (HR Executive): Returns [] — sees NO other employee's performance.
    """
    if current_user.hr_level >= 3:
        return []

    now = datetime.now(timezone.utc)
    all_apps = db.query(JobApplication).all()
    all_interviews = db.query(Interview).all()
    all_feedbacks = db.query(InterviewFeedback).all()
    feedback_iv_ids = {f.interview_id for f in all_feedbacks}

    all_logs = db.query(ActivityLog).order_by(ActivityLog.created_at.desc()).limit(400).all()
    logs_by_actor: Dict[int, List[ActivityLog]] = defaultdict(list)
    for l in all_logs:
        if l.actor_id is not None:
            logs_by_actor[l.actor_id].append(l)

    active_users = (
        db.query(User)
        .filter(User.account_status == "active", User.is_active.is_(True))
        .order_by(User.hr_level.asc(), User.full_name.asc())
        .all()
    )

    def _row(u: User) -> Dict[str, Any]:
        return _build_member_performance_row(
            u, all_apps, all_interviews, all_feedbacks, feedback_iv_ids, logs_by_actor, now
        )

    def _summarize(members: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "members_count": len(members),
            "assigned_candidates": sum(m["assigned_candidates"] for m in members),
            "screened": sum(m["screened"] for m in members),
            "interviews_assigned": sum(m["interviews_assigned"] for m in members),
            "interviews_taken": sum(m["interviews_taken"] for m in members),
            "interviews_pending": sum(m["interviews_pending"] for m in members),
            "pending_feedback": sum(m["pending_feedback"] for m in members),
            "selected": sum(m["selected"] for m in members),
            "rejected": sum(m["rejected"] for m in members),
            "on_hold": sum(m["on_hold"] for m in members),
        }

    sections: List[Dict[str, Any]] = []

    # Senior HR Manager (Level 2): ONLY own subordinates (NEVER CEO, NEVER HR Head, NEVER peer managers)
    if current_user.hr_level == 2:
        sub_ids = set(get_subordinate_ids(db, current_user.id, include_self=False))
        team_users = [u for u in active_users if u.id in sub_ids and u.hr_level >= 3]
        members = [_row(u) for u in team_users]
        sections.append({
            "section_id": f"mgr_{current_user.id}",
            "section_title": "My Team Members Performance",
            "section_badge": "My Team Only",
            "lead_name": current_user.full_name,
            "summary": _summarize(members),
            "members": members,
        })
        return sections

    # CEO (Level 0) and HR Head (Level 1): Section-wise breakdown (EXCLUDING CEO!)
    # Section 1: HR Head (Level 1) — visible to CEO (and HR Head self-view if desired)
    if current_user.hr_level == 0:
        heads = [u for u in active_users if u.hr_level == 1]
        if heads:
            h_members = [_row(u) for u in heads]
            sections.append({
                "section_id": "hr_head",
                "section_title": "HR Leadership (HR Head)",
                "section_badge": "Level 1",
                "lead_name": heads[0].full_name,
                "summary": _summarize(h_members),
                "members": h_members,
            })

    # Section 2+: One section per Senior HR Manager (Level 2) + their team members
    managers = [u for u in active_users if u.hr_level == 2]
    assigned_exec_ids = set()
    for mgr in managers:
        sub_ids = set(get_subordinate_ids(db, mgr.id, include_self=False))
        execs = [u for u in active_users if u.id in sub_ids and u.hr_level >= 3]
        for e in execs:
            assigned_exec_ids.add(e.id)
        team_rows = [_row(mgr)] + [_row(e) for e in execs]
        sections.append({
            "section_id": f"mgr_{mgr.id}",
            "section_title": f"Team: {mgr.full_name}",
            "section_badge": f"Senior HR Manager · {len(execs)} Exec(s)",
            "lead_name": mgr.full_name,
            "summary": _summarize(team_rows),
            "members": team_rows,
        })

    # Catch any active HR Executives (Level 3) not yet under a Senior HR Manager
    unassigned_execs = [u for u in active_users if u.hr_level == 3 and u.id not in assigned_exec_ids]
    if unassigned_execs:
        u_rows = [_row(u) for u in unassigned_execs]
        sections.append({
            "section_id": "unassigned_execs",
            "section_title": "HR Executives (Direct / Unassigned)",
            "section_badge": "Level 3",
            "lead_name": "HR Leadership",
            "summary": _summarize(u_rows),
            "members": u_rows,
        })

    return sections


