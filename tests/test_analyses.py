import uuid
from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy import delete

from app.core.security import create_access_token, hash_password
from app.db import AsyncSessionLocal
from app.models import AnalysisJob, Resume, User
from app.services.scoring import (
    compute_verdict,
    compute_weighted_score,
    persist_ats_ai_response,
)


def test_weighted_scoring_and_verdict_rules() -> None:
    overall, verdict, weighted = compute_weighted_score(
        {"skills": 120.0, "experience": 80.0, "education": -10.0, "certifications": 50.0},
        {"skills": 35, "experience": 35, "education": 15, "certifications": 15},
    )
    assert weighted["skills"] == 35.0
    assert weighted["education"] == 0.0
    assert overall == 70.5
    assert verdict == "moderate"
    assert compute_verdict(75.0) == "strong"
    assert compute_verdict(50.0) == "moderate"
    assert compute_verdict(49.99) == "weak"


async def test_analyses_requires_auth(client: AsyncClient) -> None:
    response = await client.get("/api/analyses")
    assert response.status_code == 401


async def test_analyses_ats_ai_contract_endpoints_and_ownership(client: AsyncClient) -> None:
    user_a_id = uuid.uuid4()
    user_b_id = uuid.uuid4()
    job_id = uuid.uuid4()
    resume_1_id = uuid.uuid4()
    resume_2_id = uuid.uuid4()

    async with AsyncSessionLocal() as db:
        user_a = User(
            id=user_a_id,
            name="Test HR A",
            email=f"hr-a-{user_a_id}@algoworks.com",
            password_hash=hash_password("TestPass@123"),
            role="hr_recruiter",
        )
        user_b = User(
            id=user_b_id,
            name="Test HR B",
            email=f"hr-b-{user_b_id}@algoworks.com",
            password_hash=hash_password("TestPass@123"),
            role="hr_recruiter",
        )
        db.add_all([user_a, user_b])
        await db.flush()

        job = AnalysisJob(
            id=job_id,
            user_id=user_a_id,
            jd_title="Senior Frontend Engineer",
            jd_text="React and TypeScript required.",
            status="processing",
            total_resumes=2,
            created_at=datetime.now(UTC),
        )
        r1 = Resume(
            id=resume_1_id,
            job_id=job_id,
            original_filename="aarav.pdf",
            file_path="db://r1",
            file_type="pdf",
            extracted_text="AARAV MEHTA React TypeScript",
            status="processing",
        )
        r2 = Resume(
            id=resume_2_id,
            job_id=job_id,
            original_filename="empty.pdf",
            file_path="db://r2",
            file_type="pdf",
            status="processing",
        )
        db.add_all([job, r1, r2])
        await db.commit()

        # Simulate ats_ai.analyze() returning a deliberately wrong overall_score (99.0);
        # server must recompute 88*0.35 + 85*0.35 + 90*0.15 + 20*0.15 = 77.05
        ats_ai_response = {
            "status": "partially_failed",
            "model_used": "claude-haiku-5-5",
            "results": [
                {
                    "resume_id": str(resume_1_id),
                    "rank": 1,
                    "status": "done",
                    "candidate_name": "Aarav Mehta",
                    "overall_score": 99.0,
                    "verdict": "weak",
                    "section_scores": {
                        "skills": 88,
                        "experience": 85,
                        "education": 90,
                        "certifications": 20,
                    },
                    "details": {
                        "sections": {
                            "skills": {
                                "matched": ["React", "TypeScript"],
                                "missing": ["Playwright"],
                                "reasoning": "Strong React/TS match.",
                            }
                        },
                        "strengths": ["Deep React/TS experience"],
                        "gaps": ["No Playwright"],
                        "recommendations": ["Advance to technical interview"],
                    },
                    "report_text": "Strong candidate for frontend role.",
                },
                {
                    "resume_id": str(resume_2_id),
                    "rank": None,
                    "status": "failed",
                    "error_message": "Resume text is empty",
                },
            ],
        }
        await persist_ats_ai_response(db, job_id, ats_ai_response)

    token_a = create_access_token(
        {"sub": str(user_a_id), "email": user_a.email, "role": user_a.role}
    )
    token_b = create_access_token(
        {"sub": str(user_b_id), "email": user_b.email, "role": user_b.role}
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    try:
        hist_res = await client.get("/api/analyses?search=Frontend", headers=headers_a)
        assert hist_res.status_code == 200
        hist_data = hist_res.json()
        assert hist_data["total"] == 1
        assert hist_data["items"][0]["status"] == "done"
        assert hist_data["items"][0]["top_score"] == 77.05
        assert hist_data["items"][0]["top_verdict"] == "strong"

        job_res = await client.get(f"/api/analyses/{job_id}", headers=headers_a)
        assert job_res.status_code == 200
        job_data = job_res.json()
        assert job_data["progress"]["done_count"] == 1
        assert job_data["progress"]["failed_count"] == 1
        assert job_data["progress"]["has_partial_failures"] is True
        assert job_data["resumes"][0]["overall_score"] == 77.05
        assert job_data["resumes"][0]["verdict"] == "strong"
        assert job_data["resumes"][1]["error_message"] == "Resume text is empty"

        detail_res = await client.get(
            f"/api/analyses/{job_id}/resumes/{resume_1_id}", headers=headers_a
        )
        assert detail_res.status_code == 200
        detail_data = detail_res.json()
        assert detail_data["extracted_text"] == "AARAV MEHTA React TypeScript"
        assert detail_data["report_text"] == "Strong candidate for frontend role."
        assert detail_data["sections"]["skills"]["weighted_points"] == 30.8
        assert detail_data["strengths"] == ["Deep React/TS experience"]

        other_job_res = await client.get(f"/api/analyses/{job_id}", headers=headers_b)
        assert other_job_res.status_code == 404
        other_detail_res = await client.get(
            f"/api/analyses/{job_id}/resumes/{resume_1_id}", headers=headers_b
        )
        assert other_detail_res.status_code == 404
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(User).where(User.id.in_([user_a_id, user_b_id])))
            await db.commit()