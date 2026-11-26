import asyncio
import logging
import uuid
from weakref import WeakKeyDictionary

from sqlalchemy import select
from sqlalchemy.orm import selectinload
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.db import AsyncSessionLocal
from app.models import AnalysisJob, Resume
from app.services.llm_provider import build_ats_provider
from app.services.scoring import persist_ats_ai_response, refresh_job_status
from ats_ai import ConfigError, RequestError, analyze
from ats_ai.providers import ProviderError

logger = logging.getLogger("app.worker")
_semaphores: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    WeakKeyDictionary()
)


def _get_job_semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _semaphores.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(max(1, settings.llm_concurrency))
        _semaphores[loop] = sem
    return sem


async def process_analysis_job(
    job_id: uuid.UUID,
    provider_name: str | None = None,
    model_name: str | None = None,
) -> None:
    async with AsyncSessionLocal() as db:
        job = await db.scalar(
            select(AnalysisJob)
            .where(AnalysisJob.id == job_id)
            .options(selectinload(AnalysisJob.resumes))
        )
        if not job:
            return

        runnable_resumes = [
            r
            for r in job.resumes
            if r.status != "failed" and r.extracted_text and r.extracted_text.strip()
        ]
        if not runnable_resumes:
            await refresh_job_status(db, job_id)
            await db.commit()
            return

        job.status = "processing"
        for resume in runnable_resumes:
            resume.status = "processing"
        await db.commit()

        request_payload = {
            "contract_version": "1.0",
            "job_id": str(job.id),
            "jd_text": job.jd_text,
            "section_weights": job.section_weights,
            "resumes": [
                {"resume_id": str(r.id), "resume_text": r.extracted_text}
                for r in runnable_resumes
            ],
        }
        runnable_ids = [r.id for r in runnable_resumes]

    try:
        provider, ats_settings = build_ats_provider(provider_name, model_name)
        async with _get_job_semaphore():
            response = await run_in_threadpool(
                analyze,
                request_payload,
                provider=provider,
                settings=ats_settings,
            )
    except (RequestError, ConfigError, ProviderError) as exc:
        logger.warning("AI analysis failed for job %s: %s", job_id, exc)
        await _fail_job_resumes(job_id, runnable_ids, str(exc))
        return
    except Exception:
        logger.exception("Unexpected worker error for job %s", job_id)
        await _fail_job_resumes(job_id, runnable_ids, "AI processing failed unexpectedly.")
        return

    async with AsyncSessionLocal() as db:
        await persist_ats_ai_response(db, job_id, response)


async def _fail_job_resumes(
    job_id: uuid.UUID,
    resume_ids: list[uuid.UUID],
    error_message: str,
) -> None:
    async with AsyncSessionLocal() as db:
        resumes = list(await db.scalars(select(Resume).where(Resume.id.in_(resume_ids))))
        for resume in resumes:
            resume.status = "failed"
            resume.error_message = error_message
        await db.flush()
        await refresh_job_status(db, job_id)
        await db.commit()