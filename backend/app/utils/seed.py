from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models import (
    ActivityLog,
    ApprovalRequest,
    Candidate,
    CandidateDocument,
    EmployeeHierarchy,
    Interview,
    InterviewFeedback,
    InterviewRound,
    JobApplication,
    JobPosition,
    Notification,
    Role,
    User,
)

settings = get_settings()

DEMO_PASSWORD = "Password@123"


def ensure_roles(db: Session) -> dict:
    specs = [
        ("CEO", "ceo", 0, "Chief Executive Officer — full organization visibility and strategic oversight."),
        ("HR Head", "hr_head", 1, "Head of Human Resources — manages Senior HR Managers, hierarchy, and recruitment operations."),
        ("Senior HR Manager", "senior_hr_manager", 2, "Manages assigned HR Executives, approves accounts, and monitors team progress."),
        ("HR Executive", "hr_executive", 3, "Handles candidate screening, interviews, feedback, and day-to-day hiring workflow."),
    ]
    roles = {}
    for name, code, level, desc in specs:
        r = db.query(Role).filter(Role.code == code).first()
        if not r:
            r = Role(name=name, code=code, level=level, description=desc)
            db.add(r)
            db.flush()
        roles[level] = r
    return roles


def ensure_ceo(db: Session, roles: dict) -> User:
    ceo = db.query(User).filter(User.hr_level == 0).first()
    if ceo:
        return ceo
    # Create ONE temporary bootstrap CEO account on a fresh DB.
    # On first login, the real CEO claims & edits their real name, email, phone & private password
    # inside the browser (hashed with bcrypt). Once claimed, needs_setup becomes False forever —
    # no developer sees the real password and no second CEO can ever be created.
    ceo = User(
        full_name="Initial CEO (Setup Pending)",
        employee_id=settings.CEO_EMPLOYEE_ID or "TW-0001",
        email=(settings.CEO_EMAIL or "ceo@touchwoodworld.com").lower(),
        phone=settings.CEO_PHONE or "+91 00000 00000",
        designation="Chief Executive Officer",
        role_id=roles[0].id,
        hr_level=0,
        password_hash=hash_password(settings.CEO_PASSWORD or "Touchwood@Temp1"),
        account_status="active",
        is_active=True,
        is_demo=False,
        needs_setup=True,
        avatar_initials="TW",
        department="Executive Leadership",
    )
    db.add(ceo)
    db.flush()
    return ceo


def _create_user(
    db: Session,
    roles: dict,
    full_name: str,
    emp_id: str,
    email: str,
    phone: str,
    designation: str,
    level: int,
    manager: User = None,
    status: str = "active",
    password: str = DEMO_PASSWORD,
    is_demo: bool = True,
) -> User:
    existing = db.query(User).filter(User.email == email.lower()).first()
    if existing:
        return existing
    initials = "".join(p[0] for p in full_name.split()[:2]).upper()
    u = User(
        full_name=full_name,
        employee_id=emp_id,
        email=email.lower(),
        phone=phone,
        designation=designation,
        role_id=roles[level].id,
        hr_level=level,
        password_hash=hash_password(password),
        account_status=status,
        is_active=(status == "active"),
        is_demo=is_demo,
        reporting_manager_id=manager.id if manager else None,
        avatar_initials=initials,
        department="Human Resources" if level > 0 else "Executive Leadership",
    )
    db.add(u)
    db.flush()
    if manager and status == "active":
        db.add(EmployeeHierarchy(
            employee_id=u.id,
            manager_id=manager.id,
            effective_from=datetime.now(timezone.utc) - timedelta(days=120),
            is_active=True,
            change_reason="DEMO initial hierarchy setup",
            assigned_by_id=manager.id,
        ))
    return u


def seed_database(db: Session) -> None:
    roles = ensure_roles(db)
    ceo = ensure_ceo(db, roles)
    db.commit()

    if not settings.SEED_DEMO_DATA:
        return

    # Skip if demo data already seeded
    if db.query(User).filter(User.is_demo.is_(True)).first():
        return

    now = datetime.now(timezone.utc)

    # Exact Touchwood World HR Hierarchy
    hr_head = _create_user(
        db, roles, "Meera Nair", "TW-0002", "hrhead@touchwoodworld.com",
        "+91 98000 00002", "VP - Head of Human Resources", 1, manager=ceo,
    )

    mgr_a = _create_user(
        db, roles, "Rohan Kulkarni", "TW-0010", "rohan.mgr@touchwoodworld.com",
        "+91 98000 00010", "Senior HR Manager (Engineering)", 2, manager=hr_head,
    )
    mgr_b = _create_user(
        db, roles, "Priya Deshmukh", "TW-0020", "priya.mgr@touchwoodworld.com",
        "+91 98000 00020", "Senior HR Manager (Product & Design)", 2, manager=hr_head,
    )
    mgr_c = _create_user(
        db, roles, "Vikram Iyer", "TW-0030", "vikram.mgr@touchwoodworld.com",
        "+91 98000 00030", "Senior HR Manager (Sales & Ops)", 2, manager=hr_head,
    )

    execs_a = [
        _create_user(db, roles, "Ananya Sharma", "TW-0101", "ananya.hr@touchwoodworld.com", "+91 98101 00001", "HR Executive", 3, manager=mgr_a),
        _create_user(db, roles, "Karthik Rao", "TW-0102", "karthik.hr@touchwoodworld.com", "+91 98101 00002", "HR Executive", 3, manager=mgr_a),
        _create_user(db, roles, "Sneha Patil", "TW-0103", "sneha.hr@touchwoodworld.com", "+91 98101 00003", "HR Executive", 3, manager=mgr_a),
    ]
    execs_b = [
        _create_user(db, roles, "Devika Menon", "TW-0104", "devika.hr@touchwoodworld.com", "+91 98101 00004", "HR Executive", 3, manager=mgr_b),
        _create_user(db, roles, "Arjun Verma", "TW-0105", "arjun.hr@touchwoodworld.com", "+91 98101 00005", "HR Executive", 3, manager=mgr_b),
        _create_user(db, roles, "Neha Kapoor", "TW-0106", "neha.hr@touchwoodworld.com", "+91 98101 00006", "HR Executive", 3, manager=mgr_b),
    ]
    execs_c = [
        _create_user(db, roles, "Siddharth Joshi", "TW-0107", "siddharth.hr@touchwoodworld.com", "+91 98101 00007", "HR Executive", 3, manager=mgr_c),
        _create_user(db, roles, "Pooja Bansal", "TW-0108", "pooja.hr@touchwoodworld.com", "+91 98101 00008", "HR Executive", 3, manager=mgr_c),
        _create_user(db, roles, "Rahul Saxena", "TW-0109", "rahul.hr@touchwoodworld.com", "+91 98101 00009", "HR Executive", 3, manager=mgr_c),
        _create_user(db, roles, "Ishita Gupta", "TW-0110", "ishita.hr@touchwoodworld.com", "+91 98101 00010", "HR Executive", 3, manager=mgr_c),
    ]
    all_execs = execs_a + execs_b + execs_c

    # Pending approval demo user
    pending_user = _create_user(
        db, roles, "Tanvi Chawla", "TW-0111", "tanvi.pending@touchwoodworld.com",
        "+91 98101 00011", "HR Executive", 3, manager=mgr_a, status="pending",
    )
    db.add(ApprovalRequest(
        user_id=pending_user.id,
        requested_manager_id=mgr_a.id,
        approver_id=mgr_a.id,
        request_type="registration",
        status="pending",
    ))

    # Demo Job Positions with Configurable Rounds
    jobs_spec = [
        {
            "title": "Senior Python FastAPI Engineer",
            "code": "TW-JOB-101",
            "department": "Engineering",
            "location": "Bengaluru (Hybrid)",
            "experience_min": 4.0,
            "experience_max": 8.0,
            "salary_range": "₹18L - ₹28L PA",
            "openings": 3,
            "description": "Design and scale high-performance FastAPI microservices, PostgreSQL schemas, and AI-powered recruitment APIs for Touchwood World.",
            "requirements": "Strong Python 3.11+, FastAPI, SQLAlchemy, PostgreSQL, REST APIs, Docker, Redis, and cloud deployment.",
            "required_skills": ["Python", "FastAPI", "PostgreSQL", "SQLAlchemy", "Docker", "REST API", "Redis", "Git"],
            "rounds": [
                (1, "Interview Round 1", "technical", 45, False),
                (2, "Interview Round 2", "practical", 60, False),
                (3, "Final HR Round", "hr", 30, True),
            ],
        },
        {
            "title": "Product Designer (Enterprise SaaS)",
            "code": "TW-JOB-102",
            "department": "Product & Design",
            "location": "Mumbai (Hybrid)",
            "experience_min": 3.0,
            "experience_max": 6.0,
            "salary_range": "₹14L - ₹22L PA",
            "openings": 2,
            "description": "Craft premium enterprise SaaS workflows, design systems, and data-dense HR analytics interfaces.",
            "requirements": "Figma mastery, design systems, B2B SaaS UX research, prototyping, accessibility standards.",
            "required_skills": ["Figma", "UI/UX", "Design Systems", "Prototyping", "User Research", "HTML", "CSS"],
            "rounds": [
                (1, "Interview Round 1", "practical", 45, False),
                (2, "Interview Round 2", "managerial", 45, False),
                (3, "Final HR Round", "hr", 30, True),
            ],
        },
        {
            "title": "AI / NLP Engineer",
            "code": "TW-JOB-103",
            "department": "Engineering",
            "location": "Remote (India)",
            "experience_min": 2.0,
            "experience_max": 6.0,
            "salary_range": "₹16L - ₹30L PA",
            "openings": 2,
            "description": "Build resume parsing, semantic job matching, LLM prompt orchestration, and evaluation pipelines using Groq and embeddings.",
            "requirements": "Python, LLMs, Prompt Engineering, Sentence Transformers, NLP, Vector Search, FastAPI.",
            "required_skills": ["Python", "Machine Learning", "NLP", "FastAPI", "PostgreSQL", "Git", "Docker"],
            "rounds": [
                (1, "Interview Round 1", "technical", 60, False),
                (2, "Interview Round 2", "technical", 45, False),
                (3, "Final HR Round", "hr", 30, True),
            ],
        },
        {
            "title": "Enterprise Sales Manager",
            "code": "TW-JOB-104",
            "department": "Sales & Operations",
            "location": "Delhi NCR",
            "experience_min": 5.0,
            "experience_max": 10.0,
            "salary_range": "₹15L - ₹24L PA + Incentives",
            "openings": 2,
            "description": "Drive B2B enterprise partnerships, manage full-cycle SaaS sales, and grow key accounts across India.",
            "requirements": "Proven B2B SaaS sales track record, CRM pipeline discipline, negotiation, executive communication.",
            "required_skills": ["Sales", "CRM", "Negotiation", "Communication", "Account Management", "Leadership"],
            "rounds": [
                (1, "Interview Round 1", "managerial", 45, False),
                (2, "Final HR Round", "hr", 30, True),
            ],
        },
    ]

    jobs = []
    for js in jobs_spec:
        rounds_def = js.pop("rounds")
        j = JobPosition(**js, created_by_id=hr_head.id, is_demo=True, status="open")
        db.add(j)
        db.flush()
        for order, name, rtype, dur, is_final in rounds_def:
            db.add(InterviewRound(
                job_position_id=j.id,
                round_order=order,
                round_name=name,
                round_type=rtype,
                duration_minutes=dur,
                is_final=is_final,
            ))
        db.flush()
        jobs.append(j)

    # 18 DEMO Candidates spanning realistic workflow stages & months
    demo_candidates = [
        ("Aditya Malhotra", "aditya.demo@example.com", "+91 90001 10001", "Bengaluru", 0, 0, 6.2, 5.0, "Infosys Digital", "30 Days", "B.Tech CS", "NIT Surathkal", 2019, ["Python", "FastAPI", "PostgreSQL", "Docker", "Redis", "Git"], ["Communication", "Agile"], "selected", 3, 91.5, 95),
        ("Kavya Krishnan", "kavya.demo@example.com", "+91 90001 10002", "Hyderabad", 0, 1, 4.8, 4.0, "TCS Cloud", "45 Days", "B.E. IT", "VIT Vellore", 2020, ["Python", "FastAPI", "SQLAlchemy", "PostgreSQL", "REST API"], ["Problem Solving", "Teamwork"], "final_hr_round", 3, 86.0, 52),
        ("Manish Tiwari", "manish.demo@example.com", "+91 90001 10003", "Pune", 0, 2, 5.5, 3.8, "Persistent Systems", "60 Days", "MCA", "Pune University", 2019, ["Python", "Django", "PostgreSQL", "Docker", "Git"], ["Leadership"], "interview_in_progress", 2, 78.5, 38),
        ("Ritika Sen", "ritika.demo@example.com", "+91 90001 10004", "Kolkata", 0, 0, 3.1, 2.0, "Wipro", "30 Days", "B.Tech IT", "Jadavpur University", 2022, ["Python", "Flask", "MySQL", "Git"], ["Communication"], "rejected", 1, 52.0, 74),
        ("Saurabh Jain", "saurabh.demo@example.com", "+91 90001 10005", "Noida", 0, 1, 7.0, 6.0, "HCLTech", "Immediate", "B.Tech CS", "DTU Delhi", 2018, ["Python", "FastAPI", "PostgreSQL", "Redis", "Kubernetes", "Docker"], ["Mentoring", "Agile"], "shortlisted", 1, 94.0, 12),
        ("Harshita Agarwal", "harshita.demo@example.com", "+91 90001 10006", "Mumbai", 1, 3, 4.2, 4.0, "Zomato Design", "30 Days", "B.Des", "NID Ahmedabad", 2020, ["Figma", "UI/UX", "Design Systems", "Prototyping", "User Research"], ["Storytelling", "Collaboration"], "selected", 3, 93.0, 82),
        ("Nikhil Bhatia", "nikhil.demo@example.com", "+91 90001 10007", "Gurugram", 1, 4, 3.5, 3.0, "MakeMyTrip", "45 Days", "B.Des", "IIT Guwahati", 2021, ["Figma", "UI/UX", "Prototyping", "HTML", "CSS"], ["Communication"], "interview_in_progress", 2, 84.0, 30),
        ("Divya Ramesh", "divya.demo@example.com", "+91 90001 10008", "Chennai", 1, 5, 2.6, 2.1, "Freshworks", "30 Days", "B.E. CS", "Anna University", 2022, ["Figma", "UI/UX", "User Research"], ["Empathy"], "hr_screening", 0, 68.5, 9),
        ("Omkar Gokhale", "omkar.demo@example.com", "+91 90001 10009", "Pune", 1, 3, 5.0, 4.2, "PubMatic", "60 Days", "M.Des", "IDC IIT Bombay", 2020, ["Figma", "Design Systems", "HTML", "CSS", "Prototyping"], ["Leadership"], "on_hold", 1, 81.0, 45),
        ("Meghna Roy", "meghna.demo@example.com", "+91 90001 10010", "Bengaluru", 2, 0, 3.8, 3.2, "Mu Sigma", "30 Days", "M.Tech AI", "IISc Bengaluru", 2021, ["Python", "Machine Learning", "NLP", "FastAPI", "Docker", "Git"], ["Research", "Communication"], "selected", 3, 95.5, 65),
        ("Varun Nambiar", "varun.demo@example.com", "+91 90001 10011", "Kochi", 2, 2, 4.0, 2.8, "Fractal Analytics", "45 Days", "B.Tech CS", "NIT Calicut", 2021, ["Python", "Machine Learning", "NLP", "SQL", "Git"], ["Analytical Thinking"], "interview_in_progress", 1, 82.0, 24),
        ("Shruti Mishra", "shruti.demo@example.com", "+91 90001 10012", "Indore", 2, 4, 2.3, 1.8, "Quantiphi", "Immediate", "B.Tech AI", "IIIT Gwalior", 2023, ["Python", "NLP", "FastAPI", "PostgreSQL"], ["Teamwork"], "application_submitted", 0, 77.5, 3),
        ("Kunal Sethi", "kunal.demo@example.com", "+91 90001 10013", "Delhi", 3, 6, 7.5, 6.5, "Salesforce India", "30 Days", "MBA Marketing", "XLRI Jamshedpur", 2018, ["Sales", "CRM", "Negotiation", "Account Management", "Leadership"], ["Communication", "Executive Presence"], "selected", 2, 92.0, 88),
        ("Aishwarya Pillai", "aishwarya.demo@example.com", "+91 90001 10014", "Mumbai", 3, 7, 5.2, 4.8, "Razorpay", "30 Days", "MBA", "SPJIMR Mumbai", 2020, ["Sales", "CRM", "Communication", "Account Management"], ["Negotiation"], "shortlisted", 1, 85.0, 15),
        ("Deepak Chauhan", "deepak.demo@example.com", "+91 90001 10015", "Jaipur", 3, 8, 6.0, 4.5, "Zoho Corp", "45 Days", "BBA", "Christ University", 2019, ["Sales", "CRM", "Communication"], ["Persistence"], "rejected", 1, 61.0, 56),
        ("Nandini Rao", "nandini.demo@example.com", "+91 90001 10016", "Bengaluru", 3, 9, 8.1, 7.0, "Atlassian Partner", "60 Days", "MBA", "IIM Lucknow", 2017, ["Sales", "CRM", "Negotiation", "Leadership", "Communication"], ["Strategy"], "interview_in_progress", 1, 89.0, 20),
        ("Pranav Deshpande", "pranav.demo@example.com", "+91 90001 10017", "Hyderabad", 0, 2, 4.5, 3.8, "Mindtree", "30 Days", "B.Tech CS", "BITS Pilani", 2020, ["Python", "FastAPI", "PostgreSQL", "Docker", "Git"], ["Agile"], "application_submitted", 0, 84.5, 2),
        ("Bhavna Sharma", "bhavna.demo@example.com", "+91 90001 10018", "Chandigarh", 1, 5, 3.9, 3.2, "Info Edge", "30 Days", "B.Des", "NIFT Delhi", 2021, ["Figma", "UI/UX", "Design Systems", "User Research"], ["Collaboration"], "application_submitted", 0, 80.0, 4),
    ]

    for idx, row in enumerate(demo_candidates, start=1):
        (name, email, phone, loc, job_idx, hr_idx, tot_exp, rel_exp, comp, notice, edu, univ, grad_yr, tech, prof, stage, unlocked, score, days_ago) = row
        job = jobs[job_idx]
        hr = all_execs[hr_idx]
        applied_dt = now - timedelta(days=days_ago)

        cand = Candidate(
            candidate_code=f"TW-CAND-{1000 + idx:04d}",
            full_name=name,
            email=email,
            phone=phone,
            location=loc,
            total_experience=tot_exp,
            relevant_experience=rel_exp,
            current_company=comp,
            current_salary="₹12L PA" if idx % 2 == 0 else "₹15L PA",
            expected_salary="₹18L PA" if idx % 2 == 0 else "₹22L PA",
            notice_period=notice,
            education=edu,
            university=univ,
            graduation_year=grad_yr,
            technical_skills=tech,
            professional_skills=prof,
            source="demo",
            is_demo=True,
            created_by_id=hr.id,
            created_at=applied_dt,
        )
        db.add(cand)
        db.flush()

        # Attach extracted demo resume text so AI Resume Analyzer & Job Matcher work immediately
        db.add(CandidateDocument(
            candidate_id=cand.id,
            doc_type="resume",
            original_filename=f"{name.replace(' ', '_')}_Resume_DEMO.txt",
            stored_filename=f"demo_resume_{idx}.txt",
            mime_type="text/plain",
            file_size=420,
            extracted_text=(
                f"{name} | {loc} | {email} | {phone}\n"
                f"Experience: {tot_exp} years total ({rel_exp} years relevant) at {comp}.\n"
                f"Education: {edu}, {univ} ({grad_yr}).\n"
                f"Technical Skills: {', '.join(tech)}.\n"
                f"Professional Skills: {', '.join(prof)}.\n"
                f"Key Highlight: Led cross-functional delivery initiatives improving team throughput and reliability."
            ),
            uploaded_by_id=hr.id,
        ))

        screening_status = "pending" if stage in ("application_submitted", "hr_screening") else (
            "rejected" if stage == "rejected" and unlocked == 0 else ("on_hold" if stage == "on_hold" else "shortlisted")
        )
        final_dec = "selected" if stage == "selected" else ("rejected" if stage == "rejected" else "pending")

        app = JobApplication(
            candidate_id=cand.id,
            job_position_id=job.id,
            assigned_hr_id=hr.id,
            current_stage=stage,
            screening_status=screening_status,
            unlocked_round_order=unlocked,
            final_decision=final_dec,
            final_decision_at=(applied_dt + timedelta(days=12)) if final_dec != "pending" else None,
            match_score=score,
            applied_at=applied_dt,
            updated_at=applied_dt + timedelta(days=1),
        )
        db.add(app)
        db.flush()

        rounds = sorted(job.rounds, key=lambda r: r.round_order)
        # Seed completed interviews & immutable feedback for advanced stages
        if stage == "selected":
            for rd in rounds:
                sched = applied_dt + timedelta(days=rd.round_order * 3)
                iv = Interview(
                    application_id=app.id, candidate_id=cand.id, round_id=rd.id,
                    round_order=rd.round_order, round_name=rd.round_name,
                    interviewer_id=hr.reporting_manager_id if rd.is_final else hr.id,
                    scheduled_by_id=hr.id, scheduled_at=sched, duration_minutes=rd.duration_minutes,
                    mode="video", meeting_link="https://meet.touchwoodworld.demo/room", status="completed",
                )
                db.add(iv)
                db.flush()
                db.add(InterviewFeedback(
                    interview_id=iv.id, application_id=app.id, candidate_id=cand.id,
                    round_id=rd.id, round_order=rd.round_order, round_name=rd.round_name,
                    technical_knowledge=5, communication=4, problem_solving=5, relevant_experience=5,
                    overall_rating=4.8, notes=f"DEMO: Strong performance in {rd.round_name}. Clear articulation and solid ownership.",
                    decision="pass", submitted_by_id=iv.interviewer_id, submitted_at=sched + timedelta(hours=2),
                ))
        elif stage == "final_hr_round" and len(rounds) >= 3:
            for rd in rounds[:2]:
                sched = applied_dt + timedelta(days=rd.round_order * 3)
                iv = Interview(
                    application_id=app.id, candidate_id=cand.id, round_id=rd.id,
                    round_order=rd.round_order, round_name=rd.round_name,
                    interviewer_id=hr.id, scheduled_by_id=hr.id, scheduled_at=sched,
                    duration_minutes=rd.duration_minutes, mode="video", status="completed",
                )
                db.add(iv)
                db.flush()
                db.add(InterviewFeedback(
                    interview_id=iv.id, application_id=app.id, candidate_id=cand.id,
                    round_id=rd.id, round_order=rd.round_order, round_name=rd.round_name,
                    technical_knowledge=4, communication=5, problem_solving=4, relevant_experience=4,
                    overall_rating=4.3, notes="DEMO: Passed technical evaluation smoothly.",
                    decision="pass", submitted_by_id=hr.id, submitted_at=sched + timedelta(hours=2),
                ))
            # Upcoming Final HR Round
            db.add(Interview(
                application_id=app.id, candidate_id=cand.id, round_id=rounds[2].id,
                round_order=rounds[2].round_order, round_name=rounds[2].round_name,
                interviewer_id=hr.reporting_manager_id, scheduled_by_id=hr.id,
                scheduled_at=now + timedelta(days=1, hours=3), duration_minutes=30,
                mode="video", meeting_link="https://meet.touchwoodworld.demo/final", status="scheduled",
            ))
        elif stage == "interview_in_progress":
            # Past interview awaiting feedback for demo alerts!
            rd1 = rounds[0]
            past_sched = now - timedelta(days=1, hours=4)
            db.add(Interview(
                application_id=app.id, candidate_id=cand.id, round_id=rd1.id,
                round_order=rd1.round_order, round_name=rd1.round_name,
                interviewer_id=hr.id, scheduled_by_id=hr.id,
                scheduled_at=past_sched, duration_minutes=45,
                mode="video", meeting_link="https://meet.touchwoodworld.demo/r1", status="completed",
            ))
            # Plus upcoming round if unlocked
            if unlocked >= 2 and len(rounds) >= 2:
                db.add(Interview(
                    application_id=app.id, candidate_id=cand.id, round_id=rounds[1].id,
                    round_order=rounds[1].round_order, round_name=rounds[1].round_name,
                    interviewer_id=hr.reporting_manager_id, scheduled_by_id=hr.id,
                    scheduled_at=now + timedelta(days=2, hours=2), duration_minutes=60,
                    mode="in_person", location="Touchwood World HQ — Room 3B", status="scheduled",
                ))
        elif stage == "rejected":
            rd1 = rounds[0]
            sched = applied_dt + timedelta(days=3)
            iv = Interview(
                application_id=app.id, candidate_id=cand.id, round_id=rd1.id,
                round_order=rd1.round_order, round_name=rd1.round_name,
                interviewer_id=hr.id, scheduled_by_id=hr.id, scheduled_at=sched,
                duration_minutes=45, mode="video", status="completed",
            )
            db.add(iv)
            db.flush()
            db.add(InterviewFeedback(
                interview_id=iv.id, application_id=app.id, candidate_id=cand.id,
                round_id=rd1.id, round_order=rd1.round_order, round_name=rd1.round_name,
                technical_knowledge=2, communication=3, problem_solving=2, relevant_experience=2,
                overall_rating=2.3, notes="DEMO: Core hands-on depth did not meet current role expectations.",
                decision="fail", submitted_by_id=hr.id, submitted_at=sched + timedelta(hours=3),
            ))

        db.add(ActivityLog(
            actor_id=hr.id, action="candidate.demo_seeded", entity_type="application",
            entity_id=app.id, summary=f"[DEMO] {name} added for {job.title} ({stage.replace('_', ' ').title()})",
            created_at=applied_dt,
        ))

    # Sample Notifications
    db.add(Notification(
        recipient_id=mgr_a.id,
        category="registration_approval",
        title="Pending HR Registration: Tanvi Chawla",
        message="Tanvi Chawla (TW-0111) requested HR Executive account approval under your team.",
        entity_type="approval_request",
        dedupe_key="demo:approval:tanvi",
    ))
    db.add(Notification(
        recipient_id=execs_a[0].id,
        category="new_candidate",
        title="New Candidate Assigned: Saurabh Jain",
        message="High match score (94%) candidate assigned for Senior Python FastAPI Engineer.",
        dedupe_key="demo:cand:saurabh",
    ))
    db.add(Notification(
        recipient_id=hr_head.id,
        category="pending_feedback",
        title="Pending Feedback Alert (DEMO)",
        message="Completed interviews in the demo pipeline are awaiting structured feedback.",
        dedupe_key="demo:feedback:head",
    ))
    db.add(Notification(
        recipient_id=ceo.id,
        category="candidate_selected",
        title="Monthly Hiring Milestone (DEMO)",
        message="4 demo candidates have reached Selected status across Engineering, Design, and Sales.",
        dedupe_key="demo:selected:ceo",
    ))

    db.commit()

