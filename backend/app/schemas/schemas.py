from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field


# =========================
# AUTH & USERS
# =========================
class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=4)


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    employee_id: str = Field(..., min_length=2, max_length=50)
    email: EmailStr
    phone: str = Field(..., min_length=6, max_length=40)
    designation: str = Field(..., min_length=2, max_length=120)
    hr_level: int = Field(..., ge=1, le=3)  # CEO cannot self-register
    reporting_manager_id: Optional[int] = None
    password: str = Field(..., min_length=6, max_length=128)
    department: Optional[str] = "Human Resources"


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=10)
    new_password: str = Field(..., min_length=6, max_length=128)


class RoleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    code: str
    level: int


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    full_name: str
    employee_id: str
    email: str
    phone: str
    designation: str
    hr_level: int
    role_code: Optional[str] = None
    role_name: Optional[str] = None
    account_status: str
    is_active: bool
    is_demo: bool = False
    needs_setup: bool = False
    reporting_manager_id: Optional[int] = None
    reporting_manager_name: Optional[str] = None
    avatar_initials: Optional[str] = None
    department: Optional[str] = None
    last_login_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class ApprovalDecisionRequest(BaseModel):
    decision: str = Field(..., pattern="^(approved|rejected)$")
    remarks: Optional[str] = None
    assigned_manager_id: Optional[int] = None


class ManagerAssignRequest(BaseModel):
    manager_id: Optional[int] = None
    reason: Optional[str] = "Reporting hierarchy updated"


class AccountStatusUpdateRequest(BaseModel):
    account_status: str = Field(..., pattern="^(active|pending|rejected|suspended)$")
    reason: Optional[str] = None


# =========================
# JOBS & INTERVIEW ROUNDS
# =========================
class InterviewRoundIn(BaseModel):
    round_order: int = Field(..., ge=1, le=10)
    round_name: str = Field(..., min_length=2, max_length=120)
    round_type: str = Field(default="technical")
    description: Optional[str] = None
    duration_minutes: int = Field(default=45, ge=15, le=240)
    is_final: bool = False


class InterviewRoundOut(InterviewRoundIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    job_position_id: int
    is_active: bool


class JobCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=160)
    code: Optional[str] = None
    department: str = Field(..., min_length=2, max_length=100)
    location: str = Field(..., min_length=2, max_length=120)
    employment_type: str = "Full-Time"
    experience_min: float = Field(default=0.0, ge=0)
    experience_max: float = Field(default=10.0, ge=0)
    salary_range: Optional[str] = None
    description: str = Field(..., min_length=10)
    requirements: Optional[str] = None
    required_skills: List[str] = Field(default_factory=list)
    openings: int = Field(default=1, ge=1)
    status: str = Field(default="open", pattern="^(open|paused|closed)$")
    rounds: Optional[List[InterviewRoundIn]] = None


class JobUpdateRequest(BaseModel):
    title: Optional[str] = None
    department: Optional[str] = None
    location: Optional[str] = None
    employment_type: Optional[str] = None
    experience_min: Optional[float] = None
    experience_max: Optional[float] = None
    salary_range: Optional[str] = None
    description: Optional[str] = None
    requirements: Optional[str] = None
    required_skills: Optional[List[str]] = None
    openings: Optional[int] = None
    status: Optional[str] = Field(default=None, pattern="^(open|paused|closed)$")


class RoundsReplaceRequest(BaseModel):
    rounds: List[InterviewRoundIn] = Field(..., min_length=1)


# =========================
# CANDIDATES & APPLICATIONS
# =========================
class CandidateCreateRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    email: EmailStr
    phone: str = Field(..., min_length=6, max_length=40)
    location: str = Field(..., min_length=2, max_length=140)
    job_position_id: int
    total_experience: float = Field(default=0.0, ge=0)
    relevant_experience: float = Field(default=0.0, ge=0)
    current_company: Optional[str] = None
    current_salary: Optional[str] = None
    expected_salary: Optional[str] = None
    notice_period: Optional[str] = None
    education: Optional[str] = None
    university: Optional[str] = None
    graduation_year: Optional[int] = None
    technical_skills: List[str] = Field(default_factory=list)
    professional_skills: List[str] = Field(default_factory=list)
    notes: Optional[str] = None
    assigned_hr_id: Optional[int] = None


class CandidateUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    location: Optional[str] = None
    total_experience: Optional[float] = None
    relevant_experience: Optional[float] = None
    current_company: Optional[str] = None
    current_salary: Optional[str] = None
    expected_salary: Optional[str] = None
    notice_period: Optional[str] = None
    education: Optional[str] = None
    university: Optional[str] = None
    graduation_year: Optional[int] = None
    technical_skills: Optional[List[str]] = None
    professional_skills: Optional[List[str]] = None
    notes: Optional[str] = None


class AssignHRRequest(BaseModel):
    assigned_hr_id: int


class ScreeningDecisionRequest(BaseModel):
    decision: str = Field(..., pattern="^(shortlisted|rejected|on_hold|hr_screening)$")
    notes: Optional[str] = None


class ResumeAnalysisSaveRequest(BaseModel):
    resume_analysis: Dict[str, Any]


# =========================
# INTERVIEWS & FEEDBACK
# =========================
class InterviewScheduleRequest(BaseModel):
    application_id: int
    round_id: Optional[int] = None
    interviewer_id: int
    scheduled_at: datetime
    duration_minutes: int = Field(default=45, ge=15, le=240)
    mode: str = Field(default="video", pattern="^(video|in_person|phone)$")
    meeting_link: Optional[str] = None
    location: Optional[str] = None
    notes: Optional[str] = None


class InterviewRescheduleRequest(BaseModel):
    scheduled_at: datetime
    duration_minutes: Optional[int] = Field(default=None, ge=15, le=240)
    mode: Optional[str] = Field(default=None, pattern="^(video|in_person|phone)$")
    meeting_link: Optional[str] = None
    location: Optional[str] = None
    interviewer_id: Optional[int] = None
    notes: Optional[str] = None


class InterviewCancelRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class InterviewFeedbackCreateRequest(BaseModel):
    technical_knowledge: int = Field(..., ge=1, le=5)
    communication: int = Field(..., ge=1, le=5)
    problem_solving: int = Field(..., ge=1, le=5)
    relevant_experience: int = Field(..., ge=1, le=5)
    overall_rating: float = Field(..., ge=1.0, le=5.0)
    notes: str = Field(..., min_length=5)
    decision: str = Field(..., pattern="^(pass|fail|hold)$")
    ai_summary_json: Optional[Dict[str, Any]] = None
    ai_approved: bool = False


# =========================
# AI REQUESTS
# =========================
class ResumeAnalyzeRequest(BaseModel):
    application_id: Optional[int] = None
    candidate_id: Optional[int] = None
    resume_text: Optional[str] = None


class JobMatchRequest(BaseModel):
    application_id: int
    custom_job_description: Optional[str] = None


class QuestionGeneratorRequest(BaseModel):
    application_id: Optional[int] = None
    job_position_id: Optional[int] = None
    job_title: Optional[str] = None
    skills: List[str] = Field(default_factory=list)
    experience_years: float = 0.0
    round_name: str = "Interview Round 1"


class FeedbackAssistantRequest(BaseModel):
    candidate_name: Optional[str] = None
    job_title: Optional[str] = None
    round_name: Optional[str] = None
    interview_notes: str = Field(..., min_length=5)
    scores: Optional[Dict[str, Any]] = None


class AssistantChatRequest(BaseModel):
    message: str = Field(..., min_length=2, max_length=2000)
    context_application_id: Optional[int] = None
    context_job_id: Optional[int] = None
    conversation_history: List[Dict[str, str]] = Field(default_factory=list)

