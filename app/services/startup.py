from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import AsyncSessionLocal
from app.models import AnalysisJob, Resume
from app.services.scoring import refresh_job_status

ORPHAN_ERROR_MESSAGE = "Server restarted while processing; please retry."


async def fail_orphaned_processing_rows(db: AsyncSession) -> tuple[int, int]:
    processing_job_ids = set(
        await db.scalars(select(AnalysisJob.id).where(AnalysisJob.status == "processing"))
    )

    if processing_job_ids:
        resume_filter = (Resume.status == "processing") | (
            Resume.job_id.in_(processing_job_ids) & Resume.status.in_(("pending", "queued"))
        )
    else:
        resume_filter = Resume.status == "processing"

    stuck_resumes = list(await db.scalars(select(Resume).where(resume_filter)))
    affected_job_ids = processing_job_ids | {r.job_id for r in stuck_resumes}

    for resume in stuck_resumes:
        resume.status = "failed"
        resume.error_message = ORPHAN_ERROR_MESSAGE

    await db.flush()
    for job_id in affected_job_ids:
        await refresh_job_status(db, job_id)

    remaining_stuck_jobs = list(
        await db.scalars(select(AnalysisJob).where(AnalysisJob.status == "processing"))
    )
    now = datetime.now(UTC)
    for job in remaining_stuck_jobs:
        job.status = "failed"
        if job.completed_at is None:
            job.completed_at = now

    await db.commit()
    return len(affected_job_ids), len(stuck_resumes)


async def run_startup_sweep() -> tuple[int, int]:
    async with AsyncSessionLocal() as db:
        return await fail_orphaned_processing_rows(db)