import asyncio
import time
import uuid

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import delete

from app.core.config import Settings
from app.core.security import hash_password
from app.db import AsyncSessionLocal
from app.models import AnalysisJob, Resume, User
from app.services import keep_alive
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


def test_keep_alive_settings_auto_enable_with_render_url() -> None:
    base_kwargs = {
        "database_url": "postgresql://postgres:postgres@localhost:5432/ats_db",
        "jwt_secret": "test-secret",
    }
    disabled = Settings(**base_kwargs)
    assert disabled.is_keep_alive_enabled is False

    from_render = Settings(
        **base_kwargs,
        render_external_url="https://ats-backend-algoworks.onrender.com/",
    )
    assert from_render.effective_keep_alive_url == "https://ats-backend-algoworks.onrender.com"
    assert from_render.is_keep_alive_enabled is True

    blank = Settings(
        **base_kwargs,
        render_external_url="https://ats-backend-algoworks.onrender.com/",
        keep_alive_enabled="",
    )
    assert blank.keep_alive_enabled is None
    assert blank.is_keep_alive_enabled is True

    explicit_off = Settings(
        **base_kwargs,
        render_external_url="https://ats-backend-algoworks.onrender.com",
        keep_alive_enabled=False,
    )
    assert explicit_off.is_keep_alive_enabled is False


async def test_ping_warm_endpoint_success_and_failure() -> None:
    seen_urls: list[str] = []

    def handler_ok(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(200, json={"status": "warm", "db": "ok", "latency_ms": 1.2})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_ok)) as mock_client:
        keep_alive.touch_activity(time.monotonic() - 1000)
        ok = await keep_alive.ping_warm_endpoint(
            "https://ats-backend-algoworks.onrender.com/",
            client=mock_client,
        )

    assert ok is True
    assert seen_urls == ["https://ats-backend-algoworks.onrender.com/api/warm"]
    assert keep_alive.seconds_since_activity() < 5.0

    def handler_fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "Database unavailable"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_fail)) as fail_client:
        failed = await keep_alive.ping_warm_endpoint(
            "https://ats-backend-algoworks.onrender.com",
            client=fail_client,
        )
    assert failed is False


async def test_keep_alive_loop_pings_only_after_idle_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pinged: list[str] = []

    async def fake_ping(base_url: str) -> bool:
        pinged.append(base_url)
        keep_alive.touch_activity()
        return True

    sleeps = 0

    async def fake_sleep(_: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps == 1:
            # Recent activity: should not trigger ping.
            keep_alive.touch_activity()
        elif sleeps == 2:
            # Simulate idle period exceeding threshold.
            keep_alive.touch_activity(time.monotonic() - 900)
        else:
            raise asyncio.CancelledError

    monkeypatch.setattr(keep_alive.asyncio, "sleep", fake_sleep)

    with pytest.raises(asyncio.CancelledError):
        await keep_alive.keep_alive_loop(
            base_url="https://ats-backend-algoworks.onrender.com",
            idle_seconds=720,
            check_interval_seconds=60,
            ping_fn=fake_ping,
        )

    assert pinged == ["https://ats-backend-algoworks.onrender.com"]


async def test_middleware_updates_keep_alive_activity(client: AsyncClient) -> None:
    keep_alive.touch_activity(time.monotonic() - 1000)
    assert keep_alive.seconds_since_activity() >= 900
    response = await client.get("/api/health")
    assert response.status_code == 200
    assert keep_alive.seconds_since_activity() < 5.0


async def test_start_and_stop_keep_alive_task(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(keep_alive.settings, "keep_alive_enabled", True)
    monkeypatch.setattr(
        keep_alive.settings,
        "keep_alive_url",
        "https://ats-backend-algoworks.onrender.com",
    )
    monkeypatch.setattr(keep_alive.settings, "keep_alive_check_interval_seconds", 60)

    task = keep_alive.start_keep_alive()
    assert task is not None
    assert not task.done()
    await keep_alive.stop_keep_alive(task)
    assert task.done()