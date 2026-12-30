# Touchwood World — AI-Powered Recruitment Management System (RMS)

An enterprise SaaS recruitment management platform built with **FastAPI, SQLAlchemy, PostgreSQL (with SQLite local fallback), Alembic, Groq AI, Sentence Transformers, HTML5/CSS3/Vanilla JS, and Chart.js**.

## Key Features

- **Premium Enterprise SaaS UI**: Dark navy sidebar, white workspace, light lavender surfaces, purple accents, Chart.js dashboards, responsive mobile drawer, modals, and toast notifications.
- **4-Level HR Hierarchy & RBAC**:
  - Level 0: **CEO** (full organization visibility, strategic dashboard)
  - Level 1: **HR Head** (all managers, teams, bottlenecks, hierarchy reassignment)
  - Level 2: **Senior HR Manager** (team progress, workload, HR Executive approvals)
  - Level 3: **HR Executive** (assigned candidates, interviews, pending feedback)
- **Authentication & Onboarding**: Login, HR Registration with level-based Reporting Manager selector, Pending Approval queue, Account Status tracker, Forgot/Reset Password.
- **Candidate Management**: Public no-login application form (`/apply.html`), manual candidate entry, resume upload (PDF/DOCX/TXT with PyMuPDF & python-docx extraction), duplicate detection, persistent candidate profiles across all rounds, search & filters, and complete activity history.
- **Stage-Gated Interview Workflow**: Configurable interview rounds per job position. Next round unlocks only after screening shortlist or previous round `Pass`. Immutable per-round feedback records (never overwrites history).
- **Interview Calendar & Management**: Month calendar view, list views (`Upcoming`, `Pending Feedback`, `Completed`, `Cancelled`), schedule, reschedule, cancel, and evaluation modal with AI Feedback Assistant.
- **Groq AI Studio** (API key secured strictly in `backend/.env`):
  - AI Resume Analyzer (editable structured JSON output)
  - AI Job Matching (skill overlap + optional Sentence Transformers cosine similarity — never auto-rejects)
  - AI Interview Question Generator (technical, practical, scenario, experience)
  - AI Feedback Assistant (requires interviewer approval checkbox)
  - AI Recruitment Insights (strictly grounded in verified DB metrics)
  - AI Recruitment Assistant Chat (RBAC-filtered context)
- **Automation & Notification Centre**: Deduplicated notifications, auto-assignment by lowest workload, reminder & pending feedback scanner, optional SMTP / Resend email delivery.
- **Reports & Analytics**: Chart.js funnel, distribution, monthly trends, workload, team comparison, pending feedback, and authorized CSV / Excel (`.xlsx`) exports.

---

## Default Clean Database & CEO Provisioning

By default `SEED_DEMO_DATA=false` — **no fake/demo data is inserted**. Only the 4 system `roles` and the provisioned CEO account from `backend/.env` are created on startup.

| Role | Level | Default Email (change in `backend/.env`) |
|---|---|---|
| CEO | Level 0 | `ceo@touchwoodworld.com` |

*(To optionally load sample demo data for testing, set `SEED_DEMO_DATA=true` in `backend/.env` before starting against an empty database.)*

---

## Windows Setup Instructions

### 1. Prerequisites
- Python **3.11+**
- PostgreSQL **14+** (recommended for production) — *Note: A local SQLite `.env` is currently pre-configured solely because PostgreSQL is not installed on this workstation; switch to PostgreSQL anytime using `.env.example`.*

### 2. Install Dependencies
```powershell
cd c:\Users\UNIVERSAL\Downloads\touchwood\backend
python -m pip install -r requirements.txt
```

*(Optional semantic matching boost: `pip install sentence-transformers`)*

### 3. Configure Environment Variables
Copy `.env.example` to `.env` (already created for local testing):
```powershell
Copy-Item .env.example .env
```
Update these keys in `backend\.env`:
- `DATABASE_URL` → Your PostgreSQL URL, e.g. `postgresql+psycopg2://postgres:yourpassword@localhost:5432/touchwood_rms`
- `GROQ_API_KEY` → Your Groq API key (never exposed to frontend)
- `JWT_SECRET_KEY` → Strong random secret key for production
- `EMAIL_PROVIDER` / `SMTP_*` or `RESEND_API_KEY` → Optional email alerts

### 4. Run Database Migrations (Alembic)
```powershell
cd c:\Users\UNIVERSAL\Downloads\touchwood\backend
alembic upgrade head
```

### 5. Start the Application Server
```powershell
cd c:\Users\UNIVERSAL\Downloads\touchwood\backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 6. Open in Browser
- Landing / Login: `http://localhost:8000/login.html`
- Public Candidate Application Form: `http://localhost:8000/apply.html`
- Interactive FastAPI Docs (Swagger): `http://localhost:8000/docs`

---

## Running Automated Tests
```powershell
cd c:\Users\UNIVERSAL\Downloads\touchwood\backend
pytest app/tests/test_api.py -v
```

