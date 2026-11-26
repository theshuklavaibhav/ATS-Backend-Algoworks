import uuid

from httpx import AsyncClient
from sqlalchemy import delete

from app.core.security import hash_password
from app.db import AsyncSessionLocal
from app.models import AnalysisJob, Resume, User
from app.services.startup import ORPHAN_ERROR_MESSAGE, fail_orphaned_processing_rows


async def test_warm_endpoint_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/api/warm")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "warm"
    assert data["db"] == "ok"
    assert isinstance(data["latency_ms"], float)


async def test_startup_sweep_cleans_orphaned_processing_rows() -> None:
    user_id = uuid.uuid4()
    processing_job_id = uuid.uuid4()
    queued_job_id = uuid.uuid4()
    done_resume_id = uuid.uuid4()
    stuck_resume_id = uuid.uuid4()
    pending_resume_id = uuid.uuid4()

    async with AsyncSessionLocal() as db:
        user = User(
            id=user_id,
            name="Test Sweep HR",
            email=f"sweep-{user_id}@algoworks.com",
            password_hash=hash_password("TestPass@123"),
            role="hr_recruiter",
        )
        db.add(user)
        await db.flush()

        processing_job = AnalysisJob(
            id=processing_job_id,
            user_id=user_id,
            jd_title="Backend Engineer",
            jd_text="FastAPI",
            status="processing",
            total_resumes=3,
        )
        queued_job = AnalysisJob(
            id=queued_job_id,
            user_id=user_id,
            jd_title="Data Analyst",
            jd_text="SQL",
            status="queued",
            total_resumes=0,
        )
        db.add_all([processing_job, queued_job])
        await db.flush()

        db.add_all(
            [
                Resume(
                    id=done_resume_id,
                    job_id=processing_job_id,
                    original_filename="done.pdf",
                    file_path="db://done",
                    file_type="pdf",
                    status="done",
                ),
                Resume(
                    id=stuck_resume_id,
                    job_id=processing_job_id,
                    original_filename="stuck.pdf",
                    file_path="db://stuck",
                    file_type="pdf",
                    status="processing",
                ),
                Resume(
                    id=pending_resume_id,
                    job_id=processing_job_id,
                    original_filename="waiting.pdf",
                    file_path="db://wait",
                    file_type="pdf",
                    status="pending",
                ),
            ]
        )
        await db.commit()

    try:
        async with AsyncSessionLocal() as db:
            await fail_orphaned_processing_rows(db)

        async with AsyncSessionLocal() as db:
            refreshed_proc_job = await db.get(AnalysisJob, processing_job_id)
            refreshed_queued_job = await db.get(AnalysisJob, queued_job_id)
            done_resume = await db.get(Resume, done_resume_id)
            stuck_resume = await db.get(Resume, stuck_resume_id)
            pending_resume = await db.get(Resume, pending_resume_id)

            assert refreshed_proc_job is not None
            assert refreshed_proc_job.status == "done"
            assert refreshed_proc_job.completed_at is not None

            assert refreshed_queued_job is not None
            assert refreshed_queued_job.status == "queued"

            assert done_resume is not None and done_resume.status == "done"
            assert stuck_resume is not None
            assert stuck_resume.status == "failed"
            assert stuck_resume.error_message == ORPHAN_ERROR_MESSAGE
            assert pending_resume is not None
            assert pending_resume.status == "failed"
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(User).where(User.id == user_id))
            await db.commit()