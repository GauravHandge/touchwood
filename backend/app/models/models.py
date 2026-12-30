from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database.session import Base


def utcnow():
    return datetime.now(timezone.utc)


class Role(Base):
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(64), unique=True, nullable=False)        # CEO, HR Head, Senior HR Manager, HR Executive
    code = Column(String(32), unique=True, nullable=False, index=True)  # ceo, hr_head, senior_hr_manager, hr_executive
    level = Column(Integer, nullable=False, index=True)           # 0, 1, 2, 3
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    users = relationship("User", back_populates="role")


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(150), nullable=False)
    employee_id = Column(String(50), unique=True, nullable=False, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    phone = Column(String(40), nullable=False)
    designation = Column(String(120), nullable=False)
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False, index=True)
    hr_level = Column(Integer, nullable=False, index=True)  # 0=CEO, 1=HR Head, 2=Senior HR Manager, 3=HR Executive
    password_hash = Column(String(255), nullable=False)

    # Account lifecycle: pending | active | rejected | suspended
    account_status = Column(String(32), nullable=False, default="pending", index=True)
    is_active = Column(Boolean, nullable=False, default=False)
    is_demo = Column(Boolean, nullable=False, default=False)
    needs_setup = Column(Boolean, nullable=False, default=False)

    # Current manager pointer (convenience; authoritative history lives in employee_hierarchy)
    reporting_manager_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    avatar_initials = Column(String(4), nullable=True)
    department = Column(String(100), nullable=True, default="Human Resources")

    last_login_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    role = relationship("Role", back_populates="users")
    reporting_manager = relationship("User", remote_side=[id], foreign_keys=[reporting_manager_id])


class EmployeeHierarchy(Base):
    """Historical and active reporting relationships. Never delete old rows when reassigning."""
    __tablename__ = "employee_hierarchy"
    __table_args__ = (
        Index("ix_emp_hierarchy_employee_active", "employee_id", "is_active"),
        Index("ix_emp_hierarchy_manager_active", "manager_id", "is_active"),
    )

    id = Column(Integer, primary_key=True, index=True)
    employee_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    manager_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    effective_from = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    effective_to = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    change_reason = Column(String(255), nullable=True)
    assigned_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    employee = relationship("User", foreign_keys=[employee_id])
    manager = relationship("User", foreign_keys=[manager_id])
    assigned_by = relationship("User", foreign_keys=[assigned_by_id])


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        Index("ix_approval_status_approver", "status", "approver_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    requested_manager_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approver_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    request_type = Column(String(50), nullable=False, default="registration")  # registration | manager_change
    status = Column(String(32), nullable=False, default="pending", index=True)   # pending | approved | rejected
    remarks = Column(Text, nullable=True)
    decided_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    user = relationship("User", foreign_keys=[user_id])
    requested_manager = relationship("User", foreign_keys=[requested_manager_id])
    approver = relationship("User", foreign_keys=[approver_id])
    decided_by = relationship("User", foreign_keys=[decided_by_id])


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token = Column(String(128), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User")


class JobPosition(Base):
    __tablename__ = "job_positions"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(160), nullable=False, index=True)
    code = Column(String(40), unique=True, nullable=False, index=True)
    department = Column(String(100), nullable=False)
    location = Column(String(120), nullable=False)
    employment_type = Column(String(50), nullable=False, default="Full-Time")
    experience_min = Column(Float, nullable=False, default=0.0)
    experience_max = Column(Float, nullable=False, default=10.0)
    salary_range = Column(String(100), nullable=True)
    description = Column(Text, nullable=False)
    requirements = Column(Text, nullable=True)
    required_skills = Column(JSON, nullable=False, default=list)
    status = Column(String(32), nullable=False, default="open", index=True)  # open | paused | closed
    openings = Column(Integer, nullable=False, default=1)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_demo = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    rounds = relationship(
        "InterviewRound",
        back_populates="job_position",
        order_by="InterviewRound.round_order",
        cascade="all, delete-orphan",
    )
    applications = relationship("JobApplication", back_populates="job_position")
    created_by = relationship("User", foreign_keys=[created_by_id])


class InterviewRound(Base):
    __tablename__ = "interview_rounds"
    __table_args__ = (
        UniqueConstraint("job_position_id", "round_order", name="uq_job_round_order"),
    )

    id = Column(Integer, primary_key=True, index=True)
    job_position_id = Column(Integer, ForeignKey("job_positions.id", ondelete="CASCADE"), nullable=False, index=True)
    round_order = Column(Integer, nullable=False)
    round_name = Column(String(120), nullable=False)  # e.g., Interview Round 1, Interview Round 2, Final HR Round
    round_type = Column(String(60), nullable=False, default="technical")  # technical | managerial | hr | practical
    description = Column(Text, nullable=True)
    duration_minutes = Column(Integer, nullable=False, default=45)
    is_final = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    job_position = relationship("JobPosition", back_populates="rounds")


class Candidate(Base):
    """One persistent profile per candidate across all rounds and applications."""
    __tablename__ = "candidates"
    __table_args__ = (
        Index("ix_candidates_email_lower", "email"),
        Index("ix_candidates_phone", "phone"),
    )

    id = Column(Integer, primary_key=True, index=True)
    candidate_code = Column(String(40), unique=True, nullable=False, index=True)
    full_name = Column(String(150), nullable=False, index=True)
    email = Column(String(255), unique=True, nullable=False)
    phone = Column(String(40), nullable=False)
    location = Column(String(140), nullable=False)
    total_experience = Column(Float, nullable=False, default=0.0)
    relevant_experience = Column(Float, nullable=False, default=0.0)
    current_company = Column(String(150), nullable=True)
    current_salary = Column(String(60), nullable=True)
    expected_salary = Column(String(60), nullable=True)
    notice_period = Column(String(60), nullable=True)
    education = Column(String(180), nullable=True)
    university = Column(String(180), nullable=True)
    graduation_year = Column(Integer, nullable=True)
    technical_skills = Column(JSON, nullable=False, default=list)
    professional_skills = Column(JSON, nullable=False, default=list)
    source = Column(String(60), nullable=False, default="public_form")  # public_form | manual | referral | demo
    notes = Column(Text, nullable=True)
    is_demo = Column(Boolean, nullable=False, default=False)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    applications = relationship("JobApplication", back_populates="candidate", cascade="all, delete-orphan")
    documents = relationship("CandidateDocument", back_populates="candidate", cascade="all, delete-orphan")
    created_by = relationship("User", foreign_keys=[created_by_id])


class JobApplication(Base):
    __tablename__ = "job_applications"
    __table_args__ = (
        UniqueConstraint("candidate_id", "job_position_id", name="uq_candidate_job_application"),
        Index("ix_app_stage_assigned", "current_stage", "assigned_hr_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    candidate_id = Column(Integer, ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True)
    job_position_id = Column(Integer, ForeignKey("job_positions.id", ondelete="RESTRICT"), nullable=False, index=True)
    assigned_hr_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    # Workflow stage:
    # application_submitted | hr_screening | shortlisted | rejected | on_hold |
    # interview_in_progress | final_hr_round | selected
    current_stage = Column(String(50), nullable=False, default="application_submitted", index=True)
    # Screening decision: pending | shortlisted | rejected | on_hold
    screening_status = Column(String(32), nullable=False, default="pending")
    screening_notes = Column(Text, nullable=True)
    screened_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    screened_at = Column(DateTime(timezone=True), nullable=True)

    # Current unlocked round order (0 = screening not passed yet; 1 = Round 1 unlocked, etc.)
    unlocked_round_order = Column(Integer, nullable=False, default=0)
    final_decision = Column(String(32), nullable=False, default="pending")  # pending | selected | rejected | on_hold
    final_decision_at = Column(DateTime(timezone=True), nullable=True)

    # AI analysis persisted for review/editing
    resume_analysis_json = Column(JSON, nullable=True)
    match_score = Column(Float, nullable=True)
    match_analysis_json = Column(JSON, nullable=True)
    ai_questions_json = Column(JSON, nullable=True)

    applied_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    candidate = relationship("Candidate", back_populates="applications")
    job_position = relationship("JobPosition", back_populates="applications")
    assigned_hr = relationship("User", foreign_keys=[assigned_hr_id])
    screened_by = relationship("User", foreign_keys=[screened_by_id])
    interviews = relationship(
        "Interview",
        back_populates="application",
        order_by="Interview.scheduled_at.desc()",
        cascade="all, delete-orphan",
    )


class Interview(Base):
    __tablename__ = "interviews"
    __table_args__ = (
        Index("ix_interviews_status_sched", "status", "scheduled_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    application_id = Column(Integer, ForeignKey("job_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    candidate_id = Column(Integer, ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True)
    round_id = Column(Integer, ForeignKey("interview_rounds.id", ondelete="RESTRICT"), nullable=False, index=True)
    round_order = Column(Integer, nullable=False)
    round_name = Column(String(120), nullable=False)

    interviewer_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    scheduled_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    scheduled_at = Column(DateTime(timezone=True), nullable=False, index=True)
    duration_minutes = Column(Integer, nullable=False, default=45)
    mode = Column(String(40), nullable=False, default="video")  # video | in_person | phone
    meeting_link = Column(String(500), nullable=True)
    location = Column(String(200), nullable=True)
    status = Column(String(32), nullable=False, default="scheduled", index=True)  # scheduled | rescheduled | completed | cancelled
    cancellation_reason = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    reschedule_count = Column(Integer, nullable=False, default=0)
    reminder_sent_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    application = relationship("JobApplication", back_populates="interviews")
    candidate = relationship("Candidate")
    round = relationship("InterviewRound")
    interviewer = relationship("User", foreign_keys=[interviewer_id])
    scheduled_by = relationship("User", foreign_keys=[scheduled_by_id])
    feedbacks = relationship(
        "InterviewFeedback",
        back_populates="interview",
        order_by="InterviewFeedback.submitted_at.desc()",
        cascade="all, delete-orphan",
    )


class InterviewFeedback(Base):
    """Immutable per-round feedback records. Never overwrite old interview records."""
    __tablename__ = "interview_feedback"

    id = Column(Integer, primary_key=True, index=True)
    interview_id = Column(Integer, ForeignKey("interviews.id", ondelete="CASCADE"), nullable=False, index=True)
    application_id = Column(Integer, ForeignKey("job_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    candidate_id = Column(Integer, ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True)
    round_id = Column(Integer, ForeignKey("interview_rounds.id", ondelete="RESTRICT"), nullable=False, index=True)
    round_order = Column(Integer, nullable=False)
    round_name = Column(String(120), nullable=False)

    technical_knowledge = Column(Integer, nullable=False)   # 1-5
    communication = Column(Integer, nullable=False)         # 1-5
    problem_solving = Column(Integer, nullable=False)       # 1-5
    relevant_experience = Column(Integer, nullable=False)   # 1-5
    overall_rating = Column(Float, nullable=False)          # 1.0-5.0
    notes = Column(Text, nullable=False)
    decision = Column(String(24), nullable=False, index=True)  # pass | fail | hold

    # Optional AI structured summary requiring interviewer approval
    ai_summary_json = Column(JSON, nullable=True)
    ai_approved = Column(Boolean, nullable=False, default=False)

    submitted_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    submitted_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    interview = relationship("Interview", back_populates="feedbacks")
    submitted_by = relationship("User", foreign_keys=[submitted_by_id])


class CandidateDocument(Base):
    __tablename__ = "candidate_documents"

    id = Column(Integer, primary_key=True, index=True)
    candidate_id = Column(Integer, ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type = Column(String(40), nullable=False, default="resume")  # resume | portfolio | cover_letter | other
    original_filename = Column(String(255), nullable=False)
    stored_filename = Column(String(255), unique=True, nullable=False)
    mime_type = Column(String(120), nullable=False)
    file_size = Column(Integer, nullable=False)
    extracted_text = Column(Text, nullable=True)
    uploaded_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    uploaded_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    candidate = relationship("Candidate", back_populates="documents")
    uploaded_by = relationship("User", foreign_keys=[uploaded_by_id])


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notif_recipient_read", "recipient_id", "is_read", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    recipient_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    category = Column(String(60), nullable=False, index=True)
    # Categories: new_candidate | candidate_assigned | interview_scheduled |
    # interview_rescheduled | pending_feedback | round_passed | candidate_selected |
    # registration_approval | account_status | interview_reminder
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    entity_type = Column(String(60), nullable=True)
    entity_id = Column(Integer, nullable=True)
    dedupe_key = Column(String(200), unique=True, nullable=True, index=True)
    is_read = Column(Boolean, nullable=False, default=False)
    read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    recipient = relationship("User", foreign_keys=[recipient_id])


class ActivityLog(Base):
    __tablename__ = "activity_logs"
    __table_args__ = (
        Index("ix_activity_entity", "entity_type", "entity_id", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    actor_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action = Column(String(100), nullable=False, index=True)
    entity_type = Column(String(60), nullable=False, index=True)
    entity_id = Column(Integer, nullable=True)
    summary = Column(String(300), nullable=False)
    details_json = Column(JSON, nullable=True)
    ip_address = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    actor = relationship("User", foreign_keys=[actor_id])

