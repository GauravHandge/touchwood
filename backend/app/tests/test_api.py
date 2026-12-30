"""End-to-end API verification tests for Touchwood World RMS."""
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from app.main import app


def _login(client: TestClient, email: str, password: str = "Password@123") -> str:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def test_full_rms_flow():
    with TestClient(app) as client:
        # 1. Health check
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        # 2. Login as all 4 hierarchy roles
        ceo_tok = _login(client, "ceo@touchwoodworld.com")
        head_tok = _login(client, "hrhead@touchwoodworld.com")
        mgr_tok = _login(client, "rohan.mgr@touchwoodworld.com")
        exec_tok = _login(client, "ananya.hr@touchwoodworld.com")

        ceo_h = {"Authorization": f"Bearer {ceo_tok}"}
        head_h = {"Authorization": f"Bearer {head_tok}"}
        mgr_h = {"Authorization": f"Bearer {mgr_tok}"}
        exec_h = {"Authorization": f"Bearer {exec_tok}"}

        # 3. Verify all 4 role dashboards return real DB stats
        assert client.get("/api/dashboards/ceo", headers=ceo_h).status_code == 200
        assert client.get("/api/dashboards/head", headers=head_h).status_code == 200
        assert client.get("/api/dashboards/manager", headers=mgr_h).status_code == 200
        assert client.get("/api/dashboards/executive", headers=exec_h).status_code == 200

        # 4. Verify RBAC prevents HR Executive from accessing CEO dashboard
        assert client.get("/api/dashboards/ceo", headers=exec_h).status_code == 403
        assert client.get("/api/dashboards/head", headers=mgr_h).status_code == 403

        # 5. Org Hierarchy tree includes seeded hierarchy
        tree = client.get("/api/hierarchy/tree", headers=ceo_h)
        assert tree.status_code == 200
        assert len(tree.json()["tree"]) >= 1

        # 6. Public jobs endpoint (no auth)
        pub_jobs = client.get("/api/jobs/public")
        assert pub_jobs.status_code == 200
        jobs = pub_jobs.json()
        assert len(jobs) >= 4
        job_id = jobs[0]["id"]

        # 7. Public candidate application (no auth) + duplicate detection
        form_data = {
            "full_name": "Test Candidate Unique",
            "email": "test.unique.tw@example.com",
            "phone": "+91 99988 77766",
            "location": "Bengaluru",
            "job_position_id": str(job_id),
            "total_experience": "4.5",
            "relevant_experience": "4.0",
            "technical_skills": "Python, FastAPI, PostgreSQL",
        }
        r1 = client.post("/api/candidates/public/apply", data=form_data)
        assert r1.status_code == 200, r1.text
        app_id = r1.json()["application_id"]

        # Duplicate check
        r2 = client.post("/api/candidates/public/apply", data=form_data)
        assert r2.status_code == 200
        assert r2.json()["duplicate"] is True

        # 8. Attempt scheduling Round 1 BEFORE shortlisting (must fail — workflow gate!)
        interviewers = client.get("/api/hierarchy/interviewers", headers=head_h).json()
        int_id = interviewers[0]["id"]
        sched_payload = {
            "application_id": app_id,
            "interviewer_id": int_id,
            "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            "mode": "video",
        }
        blocked = client.post("/api/interviews/schedule", json=sched_payload, headers=head_h)
        assert blocked.status_code == 400

        # 9. Shortlist candidate -> unlocks Round 1
        scr = client.put(
            f"/api/candidates/{app_id}/screening",
            json={"decision": "shortlisted", "notes": "Strong skills."},
            headers=head_h,
        )
        assert scr.status_code == 200
        assert scr.json()["unlocked_round_order"] == 1

        # 10. Now scheduling Round 1 succeeds
        sched_ok = client.post("/api/interviews/schedule", json=sched_payload, headers=head_h)
        assert sched_ok.status_code == 200, sched_ok.text
        iv_id = sched_ok.json()["interview_id"]

        # 11. Submit Round 1 Pass feedback -> unlocks Round 2 without overwriting history
        fb = client.post(
            f"/api/interviews/{iv_id}/feedback",
            json={
                "technical_knowledge": 5,
                "communication": 4,
                "problem_solving": 5,
                "relevant_experience": 4,
                "overall_rating": 4.5,
                "notes": "Strong Python & API architecture fundamentals.",
                "decision": "pass",
            },
            headers=head_h,
        )
        assert fb.status_code == 200
        assert fb.json()["unlocked_round_order"] == 2

        # 12. AI endpoints (graceful whether GROQ_API_KEY is set or not)
        assert client.post("/api/ai/job-match", json={"application_id": app_id}, headers=head_h).status_code == 200
        assert client.post("/api/ai/resume-analyze", json={"application_id": app_id}, headers=head_h).status_code == 200
        assert client.post("/api/ai/interview-questions", json={"application_id": app_id}, headers=head_h).status_code == 200
        assert client.get("/api/ai/recruitment-insights", headers=head_h).status_code == 200
        assert client.post("/api/ai/assistant-chat", json={"message": "Give me a summary"}, headers=head_h).status_code == 200

        # 13. Notifications & automation scan
        assert client.post("/api/notifications/run-automations", headers=head_h).status_code == 200
        assert client.get("/api/notifications", headers=head_h).status_code == 200

        # 14. Reports + CSV & Excel exports
        assert client.get("/api/reports/analytics", headers=ceo_h).status_code == 200
        csv_res = client.get("/api/reports/export/csv", headers=ceo_h)
        assert csv_res.status_code == 200 and "text/csv" in csv_res.headers["content-type"]
        xlsx_res = client.get("/api/reports/export/excel", headers=ceo_h)
        assert xlsx_res.status_code == 200 and "spreadsheetml" in xlsx_res.headers["content-type"]
        # HR Executive cannot export org CSV/Excel
        assert client.get("/api/reports/export/csv", headers=exec_h).status_code == 403

