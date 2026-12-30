import json
import logging
import re
from typing import Any, Dict, List, Optional
from app.core.config import get_settings

logger = logging.getLogger("touchwood.ai")

_st_model = None
_st_attempted = False


def _get_groq_client():
    settings = get_settings()
    if not settings.GROQ_API_KEY:
        return None
    try:
        from groq import Groq
        return Groq(api_key=settings.GROQ_API_KEY)
    except Exception as exc:
        logger.warning("Groq client initialization failed: %s", exc)
        return None


def _get_embedding_similarity(text_a: str, text_b: str) -> Optional[float]:
    """Compute optional cosine similarity using Sentence Transformers if already cached/installed."""
    global _st_model, _st_attempted
    if not text_a or not text_b:
        return None
    try:
        if not _st_attempted:
            _st_attempted = True
            from sentence_transformers import SentenceTransformer
            # Use local_files_only first so we don't stall on offline networks during requests
            _st_model = SentenceTransformer("all-MiniLM-L6-v2", local_files_only=True)
        if _st_model is None:
            return None
        from sentence_transformers import util
        emb = _st_model.encode([text_a[:3000], text_b[:3000]], convert_to_tensor=True)
        score = float(util.cos_sim(emb[0], emb[1]).item())
        return max(0.0, min(100.0, round(score * 100, 1)))
    except Exception:
        return None


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except Exception:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except Exception:
                return None
    return None


def _call_groq(system_prompt: str, user_prompt: str, json_mode: bool = False, temperature: float = 0.25) -> Optional[str]:
    client = _get_groq_client()
    if client is None:
        return None
    settings = get_settings()
    try:
        kwargs: Dict[str, Any] = {
            "model": settings.GROQ_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": 2048,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions.create(**kwargs)
        return resp.choices[0].message.content
    except Exception as exc:
        logger.warning("Groq API call failed: %s", exc)
        return None


def _is_groq_configured() -> bool:
    return bool(get_settings().GROQ_API_KEY)


# =========================
# A. AI Resume Analyzer
# =========================
def analyze_resume(resume_text: str, candidate_hint: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    text = (resume_text or "").strip()
    if not text:
        return {
            "provider": "none",
            "ai_configured": _is_groq_configured(),
            "message": "No resume text available. Upload a PDF/DOCX resume or paste resume text to analyze.",
            "summary": "",
            "technical_skills": [],
            "professional_skills": [],
            "experience_years_estimate": 0,
            "experience_history": [],
            "education": [],
            "projects": [],
            "certifications": [],
            "highlights": [],
        }

    system = (
        "You are an expert HR Resume Analyzer for Touchwood World. "
        "Extract structured candidate information strictly from the provided resume text. "
        "Do NOT invent facts. Return valid JSON with keys: "
        "summary (string), technical_skills (array of strings), professional_skills (array of strings), "
        "experience_years_estimate (number), experience_history (array of {role, company, duration, highlights}), "
        "education (array of {degree, institution, year}), projects (array of {name, tech_stack, summary}), "
        "certifications (array of strings), highlights (array of strings)."
    )
    raw = _call_groq(system, f"RESUME TEXT:\n{text[:12000]}", json_mode=True)
    if raw:
        parsed = _extract_json(raw)
        if parsed:
            parsed["provider"] = "groq"
            parsed["ai_configured"] = True
            return parsed

    # Transparent rule-based extraction fallback when GROQ_API_KEY is not configured
    known_skills = [
        "Python", "FastAPI", "Django", "Flask", "SQL", "PostgreSQL", "MySQL", "MongoDB", "Redis",
        "JavaScript", "TypeScript", "HTML", "CSS", "React", "Node.js", "Java", "Spring", "C#", ".NET",
        "AWS", "Azure", "GCP", "Docker", "Kubernetes", "Git", "CI/CD", "REST API", "GraphQL",
        "Machine Learning", "NLP", "Data Analysis", "Pandas", "Excel", "Power BI", "Tableau",
        "Sales", "CRM", "Recruitment", "Talent Acquisition", "Project Management", "Agile", "Scrum",
        "Figma", "UI/UX", "Digital Marketing", "SEO", "Communication", "Leadership",
    ]
    lower = text.lower()
    found_tech = [s for s in known_skills if s.lower() in lower]
    years_match = re.findall(r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)", lower)
    est_years = max([float(y) for y in years_match if float(y) <= 40], default=0.0)
    if not est_years and candidate_hint:
        est_years = float(candidate_hint.get("total_experience") or 0)

    return {
        "provider": "local_parser",
        "ai_configured": _is_groq_configured(),
        "notice": (
            "GROQ_API_KEY is not set in backend/.env. Showing structured keyword extraction. "
            "Add your Groq API key to enable full LLM resume analysis."
        ),
        "summary": text[:380].replace("\n", " ").strip() + ("..." if len(text) > 380 else ""),
        "technical_skills": found_tech[:18],
        "professional_skills": [s for s in ["Communication", "Leadership", "Agile", "Project Management"] if s.lower() in lower],
        "experience_years_estimate": est_years,
        "experience_history": [],
        "education": [candidate_hint["education"]] if candidate_hint and candidate_hint.get("education") else [],
        "projects": [],
        "certifications": [],
        "highlights": [line.strip() for line in text.splitlines() if len(line.strip()) > 30][:4],
    }


# =========================
# B. AI Job Matching
# =========================
def match_candidate_to_job(
    candidate_data: Dict[str, Any],
    job_data: Dict[str, Any],
    resume_text: str = "",
) -> Dict[str, Any]:
    cand_skills = list({s.strip() for s in (candidate_data.get("technical_skills", []) + candidate_data.get("professional_skills", [])) if s})
    req_skills = list({s.strip() for s in job_data.get("required_skills", []) if s})

    cand_lower = {s.lower(): s for s in cand_skills}
    resume_lower = (resume_text or "").lower()
    matching = []
    missing = []
    for req in req_skills:
        if req.lower() in cand_lower or req.lower() in resume_lower:
            matching.append(req)
        else:
            missing.append(req)

    # Skill ratio + semantic similarity if cached Sentence Transformer model is available
    skill_pct = (len(matching) / len(req_skills) * 100.0) if req_skills else 65.0
    exp = float(candidate_data.get("relevant_experience") or candidate_data.get("total_experience") or 0)
    exp_min = float(job_data.get("experience_min") or 0)
    exp_max = float(job_data.get("experience_max") or 15)
    if exp >= exp_min and exp <= exp_max + 2:
        exp_score = 100.0
    elif exp < exp_min:
        exp_score = max(25.0, (exp / max(exp_min, 1)) * 100.0)
    else:
        exp_score = 88.0

    semantic_score = _get_embedding_similarity(
        resume_text or " ".join(cand_skills),
        f"{job_data.get('title', '')} {job_data.get('description', '')} {' '.join(req_skills)}",
    )

    if semantic_score is not None:
        base_score = round(0.50 * skill_pct + 0.25 * semantic_score + 0.25 * exp_score, 1)
    else:
        base_score = round(0.70 * skill_pct + 0.30 * exp_score, 1)

    system = (
        "You are an ethical AI Recruitment Matching Assistant for Touchwood World. "
        "Compare the candidate profile/resume with the job description. "
        "IMPORTANT: Never recommend automatic rejection; provide objective human-review insights. "
        "Return valid JSON with keys: "
        "match_percentage (number 0-100), matching_skills (array), missing_skills (array), "
        "relevance_explanation (string), strengths (array), areas_to_probe (array), "
        "recommendation (string, e.g., 'Strong fit for HR screening' / 'Promising — probe missing skills')."
    )
    user = json.dumps({
        "candidate": {
            "name": candidate_data.get("full_name"),
            "total_experience": candidate_data.get("total_experience"),
            "relevant_experience": candidate_data.get("relevant_experience"),
            "skills": cand_skills,
            "education": candidate_data.get("education"),
            "current_company": candidate_data.get("current_company"),
            "resume_excerpt": resume_text[:4500],
        },
        "job": {
            "title": job_data.get("title"),
            "department": job_data.get("department"),
            "experience_range": f"{exp_min}-{exp_max} years",
            "required_skills": req_skills,
            "description": (job_data.get("description") or "")[:3000],
        },
        "baseline_metrics": {
            "skill_overlap_pct": round(skill_pct, 1),
            "experience_fit_pct": round(exp_score, 1),
            "semantic_similarity_pct": semantic_score,
        },
    })

    raw = _call_groq(system, user, json_mode=True)
    if raw:
        parsed = _extract_json(raw)
        if parsed:
            parsed["provider"] = "groq"
            parsed["ai_configured"] = True
            parsed["semantic_similarity"] = semantic_score
            parsed["auto_rejected"] = False
            return parsed

    recommendation = (
        "Strong candidate for screening — verify depth in interview."
        if base_score >= 75
        else "Worth human review — explore transferable skills and growth potential."
        if base_score >= 50
        else "Partial skill match — review resume manually before deciding (never auto-rejected)."
    )
    return {
        "provider": "deterministic_matcher",
        "ai_configured": _is_groq_configured(),
        "notice": (
            "GROQ_API_KEY is not configured in backend/.env. Score computed from verified skill overlap "
            "and experience fit" + (" plus Sentence Transformers cosine similarity." if semantic_score is not None else ".")
        ),
        "match_percentage": base_score,
        "matching_skills": matching,
        "missing_skills": missing,
        "semantic_similarity": semantic_score,
        "relevance_explanation": (
            f"Candidate matches {len(matching)} of {len(req_skills)} listed required skills "
            f"with {exp} yrs relevant experience (role targets {exp_min}-{exp_max} yrs)."
        ),
        "strengths": [f"Demonstrated {s}" for s in matching[:4]] or ["Profile submitted for manual review"],
        "areas_to_probe": [f"Assess hands-on exposure to {s}" for s in missing[:4]] or ["Validate project ownership and impact"],
        "recommendation": recommendation,
        "auto_rejected": False,
    }


# =========================
# C. AI Interview Question Generator
# =========================
def generate_interview_questions(
    job_title: str,
    skills: List[str],
    experience_years: float,
    round_name: str,
    job_description: str = "",
) -> Dict[str, Any]:
    system = (
        "You are an expert Technical & HR Interview Designer for Touchwood World. "
        "Generate tailored interview questions grouped into four categories. "
        "Return valid JSON with keys: "
        "technical_questions (array of 4 strings), "
        "practical_questions (array of 3 strings), "
        "scenario_based_questions (array of 3 strings), "
        "experience_based_questions (array of 3 strings)."
    )
    user = (
        f"Job Title: {job_title}\nRound: {round_name}\n"
        f"Candidate Experience: {experience_years} years\n"
        f"Key Skills: {', '.join(skills) if skills else 'General role competencies'}\n"
        f"Job Description excerpt: {job_description[:2000]}"
    )
    raw = _call_groq(system, user, json_mode=True, temperature=0.45)
    if raw:
        parsed = _extract_json(raw)
        if parsed:
            parsed["provider"] = "groq"
            parsed["ai_configured"] = True
            return parsed

    top = skills[:3] if skills else [job_title]
    s1 = top[0] if len(top) > 0 else "your core specialty"
    s2 = top[1] if len(top) > 1 else "system design"
    s3 = top[2] if len(top) > 2 else "collaboration"
    return {
        "provider": "template_fallback",
        "ai_configured": _is_groq_configured(),
        "notice": "GROQ_API_KEY is not configured in backend/.env. Showing role-adapted structured questions.",
        "technical_questions": [
            f"Explain the core architecture and best practices you follow when working with {s1}.",
            f"What are common performance or quality pitfalls in {s2}, and how do you prevent them?",
            f"How do you evaluate trade-offs between speed of delivery and maintainability in {job_title} work?",
            f"Walk through a complex debugging or problem-solving challenge involving {s1}.",
        ],
        "practical_questions": [
            f"Design a minimal end-to-end solution for a typical {job_title} deliverable in 15 minutes.",
            f"How would you structure testing, monitoring, or QA checks for a project using {s2}?",
            f"Show how you prioritize three competing tasks due in the same sprint.",
        ],
        "scenario_based_questions": [
            f"Suppose a critical stakeholder changes requirements 2 days before launch for a {job_title} project. How do you respond?",
            f"Imagine a production issue occurs in an area you didn't build involving {s1}. Walk us through your first hour.",
            f"How would you handle a disagreement with a senior peer on {s3} approach?",
        ],
        "experience_based_questions": [
            f"Over your {experience_years or 'past'} years of experience, which project best represents your impact and why?",
            "Tell us about a mistake or failed initiative and what concrete changes you introduced afterward.",
            f"Why are you excited about contributing as a {job_title} at Touchwood World right now?",
        ],
    }


# =========================
# D. AI Feedback Assistant
# =========================
def structure_interview_feedback(
    notes: str,
    candidate_name: str = "Candidate",
    job_title: str = "Role",
    round_name: str = "Interview Round",
    scores: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    system = (
        "You are an AI Interview Feedback Assistant for Touchwood World. "
        "Convert raw interviewer notes into fair, objective, structured feedback. "
        "Never fabricate facts not supported by the notes. Always mark requires_approval=true. "
        "Return valid JSON with keys: "
        "summary (string), strengths (array of strings), weaknesses (array of strings), "
        "follow_up_areas (array of strings), suggested_decision_rationale (string), "
        "requires_approval (boolean, always true)."
    )
    user = json.dumps({
        "candidate_name": candidate_name,
        "job_title": job_title,
        "round_name": round_name,
        "scores": scores or {},
        "raw_interviewer_notes": notes,
    })
    raw = _call_groq(system, user, json_mode=True)
    if raw:
        parsed = _extract_json(raw)
        if parsed:
            parsed["provider"] = "groq"
            parsed["ai_configured"] = True
            parsed["requires_approval"] = True
            return parsed

    sentences = [s.strip() for s in re.split(r"[.\n]+", notes) if len(s.strip()) > 6]
    return {
        "provider": "local_structurer",
        "ai_configured": _is_groq_configured(),
        "notice": "GROQ_API_KEY is not configured in backend/.env. Structured directly from your notes.",
        "summary": f"{round_name} assessment for {candidate_name} ({job_title}): {notes[:320]}",
        "strengths": sentences[:2] or ["Interviewer notes captured for review."],
        "weaknesses": [s for s in sentences if any(w in s.lower() for w in ["weak", "lack", "gap", "improve", "slow", "miss", "concern"])][:3]
        or ["No specific concerns automatically flagged — please review manually."],
        "follow_up_areas": ["Verify alignment on expectations, notice period, and role scope in the next round."],
        "suggested_decision_rationale": "Draft generated from interviewer notes. Interviewer must verify and approve before saving.",
        "requires_approval": True,
    }


# =========================
# E. AI Recruitment Insights (Verified DB Data Only)
# =========================
def generate_recruitment_insights(verified_metrics: Dict[str, Any]) -> Dict[str, Any]:
    system = (
        "You are a Senior People Analytics Advisor for Touchwood World. "
        "Analyze ONLY the verified database metrics provided. "
        "CRITICAL: NEVER invent numbers or statistics. Quote only exact figures from the input JSON. "
        "Return valid JSON with keys: "
        "executive_summary (string), bottlenecks (array of strings), "
        "team_highlights (array of strings), action_items (array of strings)."
    )
    raw = _call_groq(system, f"VERIFIED DATABASE METRICS:\n{json.dumps(verified_metrics)}", json_mode=True)
    if raw:
        parsed = _extract_json(raw)
        if parsed:
            parsed["provider"] = "groq"
            parsed["ai_configured"] = True
            parsed["verified_metrics"] = verified_metrics
            return parsed

    totals = verified_metrics.get("totals", {})
    pending_fb = totals.get("pending_feedback", 0)
    total_apps = totals.get("total_applications", 0)
    selected = totals.get("selected", 0)
    conv = totals.get("selection_conversion_pct", 0)
    stuck_screening = totals.get("awaiting_screening", 0)

    bottlenecks = []
    if pending_fb > 0:
        bottlenecks.append(f"{pending_fb} completed/past interview(s) are still awaiting feedback, blocking next-round unlocks.")
    if stuck_screening > 0:
        bottlenecks.append(f"{stuck_screening} application(s) are currently waiting in Application Submitted / HR Screening.")
    if not bottlenecks:
        bottlenecks.append("No major queue bottlenecks detected in current verified records.")

    return {
        "provider": "verified_db_rules",
        "ai_configured": _is_groq_configured(),
        "notice": "GROQ_API_KEY is not configured in backend/.env. Insights synthesized strictly from verified database counts.",
        "executive_summary": (
            f"Currently tracking {total_apps} total application(s), with {selected} selected "
            f"({conv}% selection conversion) and {pending_fb} pending interview feedback item(s)."
        ),
        "bottlenecks": bottlenecks,
        "team_highlights": [
            f"{t['manager_name']}: {t['total_candidates']} candidates, {t['selected']} selected ({t['conversion_pct']}% conversion)"
            for t in verified_metrics.get("team_comparison", [])[:5]
        ] or ["Team metrics appear as HR Managers supervise active candidate pipelines."],
        "action_items": [
            "Prioritize clearing pending interview feedback to unlock downstream rounds faster.",
            "Review applications awaiting initial HR screening daily to improve candidate turnaround.",
            "Add GROQ_API_KEY in backend/.env to unlock deeper natural-language executive insights.",
        ],
        "verified_metrics": verified_metrics,
    }


# =========================
# F. AI Recruitment Assistant Chat
# =========================
def recruitment_assistant_chat(
    message: str,
    context_summary: Dict[str, Any],
    history: List[Dict[str, str]],
) -> Dict[str, Any]:
    system = (
        "You are Touchwood AI, the enterprise Recruitment Intelligence Assistant for Touchwood World RMS. "
        "You strictly enforce RBAC: ONLY reference candidates, jobs, interviews, feedback, and numbers present in AUTHORIZED CONTEXT below. "
        "CRITICAL RULES:\n"
        "- Never invent candidate profiles, skills, interview scores, or statistics.\n"
        "- When asked 'who is the best fit' for a job, compare the candidates' skills, relevant experience, notice period, match score, education, resume excerpt, and interview feedback against that job's required_skills & experience_range, rank them clearly, and explain WHY with evidence.\n"
        "- Never tell HR to auto-reject purely by score; always present objective human-review recommendations.\n"
        "- Format answers cleanly with short bold headings, bullet points, exact candidate codes (e.g., TW-CAND-1001), match percentages, and actionable next steps."
    )
    client = _get_groq_client()
    settings = get_settings()
    if client:
        try:
            ctx_str = json.dumps(context_summary, ensure_ascii=False)[:14000]
            messages = [{"role": "system", "content": f"{system}\n\nAUTHORIZED CONTEXT:\n{ctx_str}"}]
            for h in (history or [])[-8:]:
                if h.get("role") in ("user", "assistant") and h.get("content"):
                    messages.append({"role": h["role"], "content": h["content"][:1500]})
            messages.append({"role": "user", "content": message})
            resp = client.chat.completions.create(
                model=settings.GROQ_MODEL,
                messages=messages,
                temperature=0.25,
                max_tokens=1600,
            )
            return {
                "provider": "groq",
                "model": settings.GROQ_MODEL,
                "ai_configured": True,
                "reply": resp.choices[0].message.content,
            }
        except Exception as exc:
            logger.warning("Groq chat failed: %s", exc)

    # Honest DB-backed fallback response
    totals = context_summary.get("totals", {})
    cands = context_summary.get("candidates_sample", [])
    q = message.lower()
    if "pending" in q or "feedback" in q:
        reply = (
            f"Based on your authorized records, there are **{totals.get('pending_feedback', 0)}** pending feedback "
            f"item(s) and **{totals.get('upcoming_interviews', 0)}** upcoming interview(s)."
        )
    elif "summary" in q or "stat" in q or "overview" in q or "how many" in q:
        reply = (
            f"Here is your authorized Touchwood World snapshot:\n"
            f"- Applications: **{totals.get('total_applications', 0)}**\n"
            f"- Selected: **{totals.get('selected', 0)}**\n"
            f"- Rejected: **{totals.get('rejected', 0)}**\n"
            f"- Upcoming Interviews: **{totals.get('upcoming_interviews', 0)}**\n"
            f"- Pending Feedback: **{totals.get('pending_feedback', 0)}**"
        )
    elif cands and any(w in q for w in ["candidate", "list", "who", "top", "match"]):
        lines = [f"- **{c['name']}** — {c['job']} ({c['stage']}, Match: {c.get('match_score') or 'N/A'}%)" for c in cands[:6]]
        reply = "Authorized candidates in your scope:\n" + "\n".join(lines)
    else:
        reply = (
            "I currently have access to your authorized Touchwood World recruitment snapshot "
            f"({totals.get('total_applications', 0)} applications, {totals.get('selected', 0)} selected, "
            f"{totals.get('pending_feedback', 0)} pending feedback). "
            "Configure `GROQ_API_KEY` in `backend/.env` for full conversational Groq AI responses, "
            "job description drafting, and custom Q&A."
        )

    return {
        "provider": "authorized_db_assistant",
        "ai_configured": _is_groq_configured(),
        "reply": reply,
    }


# =========================
# G. AI Job Description Generator
# =========================
def generate_job_description(title: str, department: str, location: str, experience_hint: str = "") -> Dict[str, Any]:
    system = (
        "You are an expert HR Specialist for Touchwood World (Resorts, Hospitality & Corporate). "
        "Draft a crisp, engaging job description for the given role. "
        "Return valid JSON with keys: "
        "description (string, 2-3 short paragraphs + key responsibilities), "
        "required_skills (array of 6-10 concise skill strings), "
        "experience_min (number), experience_max (number), "
        "salary_range (string suggestion), "
        "suggested_rounds (array of {round_order, round_name, round_type, duration_minutes, is_final})."
    )
    user = f"Role Title: {title}\nDepartment: {department}\nLocation: {location}\nNotes: {experience_hint}"
    raw = _call_groq(system, user, json_mode=True, temperature=0.4)
    if raw:
        parsed = _extract_json(raw)
        if parsed:
            parsed["provider"] = "groq"
            return parsed

    return {
        "provider": "template_fallback",
        "description": (
            f"Touchwood World is hiring a {title} to join our {department} team in {location}. "
            "You will drive operational excellence, collaborate across teams, and deliver memorable guest/business outcomes.\n\n"
            "Key Responsibilities:\n"
            f"- Own end-to-end execution of {title} responsibilities.\n"
            "- Maintain Touchwood World quality, service, and safety standards.\n"
            "- Collaborate closely with managers and report weekly progress."
        ),
        "required_skills": [department, "Communication", "Teamwork", "Problem Solving", "Customer Focus", "Time Management"],
        "experience_min": 2,
        "experience_max": 5,
        "salary_range": "Competitive (Based on Experience)",
        "suggested_rounds": [
            {"round_order": 1, "round_name": "Interview Round 1", "round_type": "technical", "duration_minutes": 45, "is_final": False},
            {"round_order": 2, "round_name": "Final HR Round", "round_type": "hr", "duration_minutes": 30, "is_final": True},
        ],
    }


# =========================
# H. AI Offer Letter Draft Generator
# =========================
def generate_offer_letter_draft(
    candidate_name: str,
    job_title: str,
    department: str,
    location: str,
    offered_salary: str,
    joining_date: str,
    hr_name: str,
    hr_designation: str = "Human Resources",
) -> Dict[str, Any]:
    today = __import__("datetime").datetime.now().strftime("%d %B %Y")
    system = (
        "Draft a warm, formal, professional Offer Letter for Touchwood World. "
        "Include ONLY the exact details provided (never invent perks, bonuses, or legal clauses). "
        "Return clean plain text ready for HR review and editing."
    )
    user = (
        f"Date: {today}\nCandidate: {candidate_name}\nPosition: {job_title}\n"
        f"Department: {department}\nLocation: {location}\nOffered Compensation: {offered_salary}\n"
        f"Joining Date: {joining_date}\nSignatory: {hr_name}, {hr_designation}, Touchwood World"
    )
    raw = _call_groq(system, user, json_mode=False, temperature=0.25)
    if raw:
        return {"provider": "groq", "offer_letter": raw.strip()}

    letter = (
        f"Date: {today}\n\n"
        f"Dear {candidate_name},\n\n"
        f"Subject: Offer of Employment — {job_title} at Touchwood World\n\n"
        f"We are delighted to offer you the position of {job_title} in our {department} department at "
        f"Touchwood World ({location}). Your anticipated joining date is {joining_date}.\n\n"
        f"Offered Compensation: {offered_salary}\n\n"
        "Please reply with your signed acceptance to confirm your joining. We look forward to welcoming you "
        "to the Touchwood World family!\n\n"
        f"Warm regards,\n{hr_name}\n{hr_designation}\nTouchwood World"
    )
    return {"provider": "template_fallback", "offer_letter": letter}


