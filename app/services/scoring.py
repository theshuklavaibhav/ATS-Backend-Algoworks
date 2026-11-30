import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AnalysisJob, Resume, ResumeScore
from app.schemas.analysis import ATSAnalyzeResponse, ATSResultItem, LLMEvaluationResult

DEFAULT_WEIGHTS: dict[str, float] = {
    "skills": 35.0,
    "experience": 35.0,
    "education": 15.0,
    "certifications": 15.0,
}

SECTION_KEYS = ("skills", "experience", "education", "certifications")


def clamp_score(value: float) -> float:
    return max(0.0, min(100.0, float(value)))


def to_decimal(value: float) -> Decimal:
    return Decimal(str(round(clamp_score(value), 2))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def compute_verdict(overall_score: float) -> str:
    if overall_score >= 75.0:
        return "strong"
    if overall_score >= 50.0:
        return "moderate"
    return "weak"


def normalize_weights(section_weights: dict[str, float] | None) -> dict[str, float]:
    raw = {k: float((section_weights or {}).get(k, DEFAULT_WEIGHTS[k])) for k in SECTION_KEYS}
    total = sum(raw.values())
    if total <= 0:
        return dict(DEFAULT_WEIGHTS)
    return {k: (v / total) * 100.0 for k, v in raw.items()}


def compute_weighted_score(
    section_scores: dict[str, float | None],
    section_weights: dict[str, float] | None = None,
) -> tuple[float, str, dict[str, float]]:
    base_weights = normalize_weights(section_weights)
    applicable_keys = [k for k in SECTION_KEYS if section_scores.get(k) is not None]
    applicable_weight_sum = sum(base_weights[k] for k in applicable_keys)

    weighted_points: dict[str, float] = {k: 0.0 for k in SECTION_KEYS}
    total_score = 0.0

    if applicable_weight_sum > 0:
        for key in applicable_keys:
            clamped = clamp_score(float(section_scores[key]))  # type: ignore[arg-type]
            effective_weight = (base_weights[key] / applicable_weight_sum) * 100.0
            pts = round((clamped * effective_weight) / 100.0, 2)
            weighted_points[key] = pts
            total_score += (clamped * effective_weight) / 100.0

    overall = round(clamp_score(total_score), 2)
    return overall, compute_verdict(overall), weighted_points


def _is_non_jd_result(item: ATSResultItem) -> bool:
    scores = item.section_scores or {}
    details = item.details or {}
    sections_map = details.get("sections") if isinstance(details.get("sections"), dict) else details

    for key in ("skills", "experience", "education"):
        score_val = scores.get(key)
        sec = sections_map.get(key, {}) if isinstance(sections_map, dict) else {}
        matched = sec.get("matched", []) if isinstance(sec, dict) else []
        missing = sec.get("missing", []) if isinstance(sec, dict) else []
        if score_val != 100 or matched or missing:
            return False
    return True


async def refresh_job_status(db: AsyncSession, job_id: uuid.UUID) -> None:
    job = await db.scalar(select(AnalysisJob).where(AnalysisJob.id == job_id))
    if not job:
        return

    statuses = list(await db.scalars(select(Resume.status).where(Resume.job_id == job_id)))
    if not statuses:
        return

    if any(s in ("pending", "queued", "processing") for s in statuses):
        if any(s == "processing" for s in statuses):
            job.status = "processing"
        return

    if all(s == "failed" for s in statuses):
        job.status = "failed"
    else:
        job.status = "done"
    job.completed_at = datetime.now(UTC)


async def _upsert_resume_score(
    db: AsyncSession,
    resume: Resume,
    weights: dict[str, float] | None,
    raw_scores: dict[str, float | None],
    candidate_name: str | None,
    summary: str | None,
    details_payload: dict[str, Any],
    model_used: str,
    extracted_text: str | None = None,
) -> ResumeScore:
    overall, verdict, _ = compute_weighted_score(raw_scores, weights)

    score_row = await db.scalar(select(ResumeScore).where(ResumeScore.resume_id == resume.id))
    if score_row is None:
        score_row = ResumeScore(resume_id=resume.id)
        db.add(score_row)

    score_row.candidate_name = candidate_name
    score_row.overall_score = to_decimal(overall)
    score_row.verdict = verdict
    score_row.summary = summary
    score_row.skills_score = to_decimal(raw_scores.get("skills") or 0.0)
    score_row.experience_score = to_decimal(raw_scores.get("experience") or 0.0)
    score_row.education_score = to_decimal(raw_scores.get("education") or 0.0)
    score_row.certifications_score = to_decimal(raw_scores.get("certifications") or 0.0)
    score_row.details = details_payload
    score_row.model_used = model_used

    if extracted_text is not None:
        resume.extracted_text = extracted_text
    resume.status = "done"
    resume.error_message = None
    return score_row


async def persist_resume_score(
    db: AsyncSession,
    resume_id: uuid.UUID,
    evaluation: LLMEvaluationResult,
    model_used: str,
    extracted_text: str | None = None,
) -> ResumeScore:
    resume = await db.scalar(select(Resume).where(Resume.id == resume_id))
    if not resume:
        raise ValueError(f"Resume {resume_id} not found")

    job = await db.scalar(select(AnalysisJob).where(AnalysisJob.id == resume.job_id))
    weights = job.section_weights if job else DEFAULT_WEIGHTS

    raw_scores: dict[str, float | None] = {
        "skills": evaluation.sections.skills.score,
        "experience": evaluation.sections.experience.score,
        "education": evaluation.sections.education.score,
        "certifications": evaluation.sections.certifications.score,
    }
    details_payload = {
        "sections": {
            "skills": evaluation.sections.skills.model_dump(),
            "experience": evaluation.sections.experience.model_dump(),
            "education": evaluation.sections.education.model_dump(),
            "certifications": evaluation.sections.certifications.model_dump(),
        },
        "strengths": evaluation.strengths,
        "gaps": evaluation.gaps,
        "recommendations": evaluation.recommendations,
    }

    score_row = await _upsert_resume_score(
        db=db,
        resume=resume,
        weights=weights,
        raw_scores=raw_scores,
        candidate_name=evaluation.candidate_name,
        summary=evaluation.summary,
        details_payload=details_payload,
        model_used=model_used,
        extracted_text=extracted_text,
    )
    await db.flush()
    await refresh_job_status(db, resume.job_id)
    await db.commit()
    await db.refresh(score_row)
    return score_row


async def persist_ats_ai_response(
    db: AsyncSession,
    job_id: uuid.UUID,
    raw_response: dict[str, Any],
) -> None:
    parsed = ATSAnalyzeResponse.model_validate(raw_response)
    job = await db.scalar(select(AnalysisJob).where(AnalysisJob.id == job_id))
    if not job:
        raise ValueError(f"AnalysisJob {job_id} not found")

    resumes_by_id = {
        r.id: r
        for r in await db.scalars(select(Resume).where(Resume.job_id == job_id))
    }

    for item in parsed.results:
        resume = resumes_by_id.get(item.resume_id)
        if not resume:
            continue

        if item.status == "failed":
            resume.status = "failed"
            resume.error_message = item.error_message or "AI analysis failed"
            continue

        if _is_non_jd_result(item):
            resume.status = "failed"
            resume.error_message = (
                "Job description did not contain recognizable hiring requirements."
            )
            continue

        details_payload = dict(item.details or {})
        if item.report_text is not None:
            details_payload["report_text"] = item.report_text

        summary = item.summary or details_payload.get("summary") or item.report_text
        candidate_name = item.candidate_name or details_payload.get("candidate_name")

        await _upsert_resume_score(
            db=db,
            resume=resume,
            weights=job.section_weights,
            raw_scores=item.section_scores or {},
            candidate_name=candidate_name,
            summary=summary,
            details_payload=details_payload,
            model_used=parsed.model_used,
        )

    await db.flush()
    await refresh_job_status(db, job_id)
    await db.commit()


async def mark_resume_failed(
    db: AsyncSession,
    resume_id: uuid.UUID,
    error_message: str,
) -> None:
    resume = await db.scalar(select(Resume).where(Resume.id == resume_id))
    if not resume:
        return

    resume.status = "failed"
    resume.error_message = error_message
    await db.flush()
    await refresh_job_status(db, resume.job_id)
    await db.commit()