import io
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from docx import Document
from httpx import AsyncClient
from sqlalchemy import delete, select

from app.core.security import create_access_token, hash_password
from app.db import AsyncSessionLocal, engine
from app.models import StoredFile, User
from app.services.llm_provider import GeminiProvider, build_ats_provider
from app.services.parser import FileParseError, extract_text_async
from app.services.storage import DatabaseStorage


async def test_logout_endpoint(client: AsyncClient) -> None:
    response = await client.post("/api/auth/logout")
    assert response.status_code == 200
    assert response.json()["message"] == "Logged out successfully"


async def test_parser_docx_txt_and_empty_pdf() -> None:
    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph("Priya Sharma - Python FastAPI Engineer")
    doc.save(buf)

    ext, docx_text = await extract_text_async("priya.docx", buf.getvalue())
    assert ext == "docx"
    assert "Priya Sharma" in docx_text

    ext_txt, txt_text = await extract_text_async("resume.txt", b"React TypeScript Developer")
    assert ext_txt == "txt"
    assert "React TypeScript" in txt_text

    with pytest.raises(FileParseError):
        await extract_text_async("broken.pdf", b"not-a-valid-pdf")


async def test_database_storage_roundtrip() -> None:
    key = f"test/{uuid.uuid4()}.txt"
    try:
        async with AsyncSessionLocal() as db:
            storage = DatabaseStorage(db)
            uri = await storage.save(key, "sample.txt", "text/plain", b"hello-bytes")
            await db.commit()
            assert uri == f"db://{key}"
            loaded = await storage.get(key)
            assert loaded == b"hello-bytes"
            await storage.delete(key)
            await db.commit()
            assert await storage.get(key) is None
    finally:
        await engine.dispose()


def test_build_ats_provider_gemini_and_claude(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-ant-key")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gem-key")

    claude_provider, _ = build_ats_provider("claude", "claude-haiku-5-5")
    assert claude_provider.name == "claude"
    assert claude_provider.model == "claude-haiku-5-5"

    gemini_provider, _ = build_ats_provider("gemini", "gemini-2.5-flash")
    assert isinstance(gemini_provider, GeminiProvider)
    assert gemini_provider.name == "gemini"
    assert gemini_provider.model == "gemini-2.5-flash"


async def test_upload_and_background_worker_end_to_end(client: AsyncClient) -> None:
    user_id = uuid.uuid4()
    async with AsyncSessionLocal() as db:
        user = User(
            id=user_id,
            name="Upload Test HR",
            email=f"upload-{user_id}@algoworks.com",
            password_hash=hash_password("TestPass@123"),
            role="hr_recruiter",
        )
        db.add(user)
        await db.commit()

    token = create_access_token({"sub": str(user_id), "email": user.email, "role": user.role})
    headers = {"Authorization": f"Bearer {token}"}

    def fake_analyze(request: dict, **kwargs: object) -> dict:
        rid = request["resumes"][0]["resume_id"]
        return {
            "status": "done",
            "model_used": "gemini-2.5-flash",
            "results": [
                {
                    "resume_id": rid,
                    "rank": 1,
                    "status": "done",
                    "candidate_name": "Rohan Verma",
                    "section_scores": {
                        "skills": 90,
                        "experience": 80,
                        "education": 80,
                        "certifications": 60,
                    },
                    "details": {
                        "skills": {
                            "matched": ["Python", "FastAPI"],
                            "missing": [],
                            "reasoning": "Strong Python API experience.",
                        },
                        "recommendations": ["Proceed to technical round"],
                    },
                    "report_text": "Strong backend fit.",
                }
            ],
        }

    try:
        bad_res = await client.post(
            "/api/analyses",
            headers=headers,
            files=[("resumes", ("cv.txt", b"Python developer", "text/plain"))],
        )
        assert bad_res.status_code == 400

        fake_provider = SimpleNamespace(name="gemini", model="gemini-2.5-flash")
        with (
            patch(
                "app.workers.analyzer.build_ats_provider",
                return_value=(fake_provider, SimpleNamespace()),
            ),
            patch("app.workers.analyzer.analyze", side_effect=fake_analyze),
        ):
            res = await client.post(
                "/api/analyses",
                headers=headers,
                data={
                    "jd_title": "Backend FastAPI Engineer",
                    "jd_text": "Looking for Python and FastAPI developer.",
                    "provider": "gemini",
                },
                files=[
                    ("resumes", ("rohan.txt", b"Rohan Verma Python FastAPI", "text/plain")),
                    ("resumes", ("scanned.pdf", b"corrupt-pdf", "application/pdf")),
                ],
            )

        assert res.status_code == 202
        created = res.json()
        assert created["total_resumes"] == 2
        job_id = created["job_id"]

        poll = await client.get(f"/api/analyses/{job_id}", headers=headers)
        assert poll.status_code == 200
        poll_data = poll.json()
        assert poll_data["progress"]["done_count"] == 1
        assert poll_data["progress"]["failed_count"] == 1
        assert poll_data["resumes"][0]["candidate_name"] == "Rohan Verma"
        assert poll_data["resumes"][0]["overall_score"] == 80.5
        assert poll_data["resumes"][1]["status"] == "failed"

        async with AsyncSessionLocal() as db:
            stored_count = len(
                list(
                    await db.scalars(
                        select(StoredFile).where(
                            StoredFile.storage_key.like(f"jobs/{job_id}/%")
                        )
                    )
                )
            )
            assert stored_count == 2
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(
                delete(StoredFile).where(StoredFile.storage_key.like("jobs/%"))
            )
            await db.execute(delete(User).where(User.id == user_id))
            await db.commit()

async def test_gibberish_jd_rejected_and_non_jd_100_blocked(client: AsyncClient) -> None:
    user_id = uuid.uuid4()
    async with AsyncSessionLocal() as db:
        db.add(
            User(
                id=user_id,
                name="JD Guard HR",
                email=f"jdguard-{user_id}@algoworks.com",
                password_hash=hash_password("TestPass@123"),
                role="hr_recruiter",
            )
        )
        await db.commit()

    token = create_access_token(
        {"sub": str(user_id), "email": f"jdguard-{user_id}@algoworks.com", "role": "hr_recruiter"}
    )
    headers = {"Authorization": f"Bearer {token}"}

    try:
        for bad_jd in (
            "string",
            "asdfghjkl zxcvbnm lkjhgfdsa",
            "test test test test test",
            "12345 67890 !@#",
        ):
            res = await client.post(
                "/api/analyses",
                headers=headers,
                data={"jd_text": bad_jd},
                files=[("resumes", ("cv.txt", b"Python FastAPI developer", "text/plain"))],
            )
            assert res.status_code == 400
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(User).where(User.id == user_id))
            await db.commit()
