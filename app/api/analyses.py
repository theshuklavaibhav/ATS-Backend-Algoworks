import json
import math
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_recruiter
from app.core.config import settings
from app.db import get_db
from app.models import AnalysisJob, Resume, User
from app.schemas.analysis import (
    AnalysisCreateResponse,
    AnalysisHistoryItem,
    AnalysisHistoryResponse,
    AnalysisJobDetailResponse,
    HistorySummaryStats,
    JobProgressStats,
    ResumeCardItem,
    ResumeDetailResponse,
    SectionCardSummary,
    SectionDetailItem,
)
from app.services.parser import (
    ALLOWED_EXTENSIONS,
    FileParseError,
    extract_text_async,
    get_file_extension,
)
from app.services.scoring import DEFAULT_WEIGHTS, SECTION_KEYS, normalize_weights
from app.services.storage import DatabaseStorage
from app.workers.analyzer import process_analysis_job

router = APIRouter(prefix="/api/analyses", tags=["analyses"])


def _looks_like_real_word(word: str) -> bool:
    lower = word.lower()
    if len(lower) == 1:
        return lower in {"a", "i", "c", "r"}
    if len(lower) > 30:
        return False
    if re.search(r"(.)\1{3,}", lower):
        return False
    if re.search(r"[bcdfghjklmnpqrstvwxz]{6,}", lower):
        return False
    has_vowel = bool(re.search(r"[aeiouy]", lower))
    is_short_acronym = word.isupper() and 2 <= len(word) <= 6
    return has_vowel or is_short_acronym


def _validate_jd_text(jd_text: str) -> None:
    cleaned = jd_text.strip()
    words = re.findall(r"[A-Za-z]+", cleaned)
    real_words = [w for w in words if _looks_like_real_word(w)]
    unique_real = {w.lower() for w in real_words}

    if len(cleaned) < 20 or len(real_words) < 4 or len(unique_real) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Please provide a valid job description with meaningful requirements "
                "(at least 20 characters and 4 real words)."
            ),
        )

    if len(words) >= 4 and (len(real_words) / len(words)) < 0.6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Job description appears to be invalid or gibberish text.",
        )


def _parse_section_weights(raw_weights: str | None) -> dict[str, float]:
    if not raw_weights or not raw_weights.strip():
        return {k: int(v) for k, v in DEFAULT_WEIGHTS.items()}
    try:
        parsed = json.loads(raw_weights)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="section_weights must be valid JSON",
        ) from exc

    if not isinstance(parsed, dict) or set(parsed.keys()) != set(SECTION_KEYS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"section_weights must contain exact keys: {', '.join(SECTION_KEYS)}",
        )

    weights: dict[str, float] = {}
    for key in SECTION_KEYS:
        val = parsed[key]
        if not isinstance(val, (int, float)) or val < 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Weight for {key} must be a non-negative number",
            )
        weights[key] = float(val)

    if round(sum(weights.values()), 2) != 100.0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="section_weights must add up to 100",
        )
    return {k: int(v) if float(v).is_integer() else v for k, v in weights.items()}


@router.post(
    "",
    response_model=AnalysisCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_analysis(
    background_tasks: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_recruiter)],
    db: Annotated[AsyncSession, Depends(get_db)],
    resumes: Annotated[list[UploadFile], File()],
    jd_text: Annotated[str | None, Form()] = None,
    jd_file: Annotated[UploadFile | None, File()] = None,
    jd_title: Annotated[str | None, Form()] = None,
    section_weights: Annotated[str | None, Form()] = None,
    provider: Annotated[str | None, Form()] = None,
    model: Annotated[str | None, Form()] = None,
) -> AnalysisCreateResponse:
    if not resumes or len(resumes) > settings.max_resumes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Upload between 1 and {settings.max_resumes} resumes",
        )

    max_bytes = settings.max_file_mb * 1024 * 1024
    storage = DatabaseStorage(db)
    job_id = uuid.uuid4()

    resolved_jd_text = (jd_text or "").strip()
    jd_file_path: str | None = None

    if jd_file is not None and jd_file.filename:
        jd_ext = get_file_extension(jd_file.filename)
        if jd_ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported JD file type: .{jd_ext}",
            )
        jd_bytes = await jd_file.read()
        if len(jd_bytes) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"JD file exceeds {settings.max_file_mb} MB limit",
            )
        jd_file_path = await storage.save(
            storage_key=f"jobs/{job_id}/jd_{jd_file.filename}",
            filename=jd_file.filename,
            content_type=jd_file.content_type or "application/octet-stream",
            data=jd_bytes,
        )
        if not resolved_jd_text:
            try:
                _, resolved_jd_text = await extract_text_async(jd_file.filename, jd_bytes)
            except FileParseError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Could not read JD file: {exc}",
                ) from exc

    if not resolved_jd_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either jd_text or a readable jd_file",
        )

    _validate_jd_text(resolved_jd_text)
    parsed_weights = _parse_section_weights(section_weights)

    resume_rows: list[Resume] = []
    for upload in resumes:
        filename = upload.filename or "resume.txt"
        ext = get_file_extension(filename)
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported resume file type for {filename}: .{ext}",
            )
        file_bytes = await upload.read()
        if len(file_bytes) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Resume {filename} exceeds {settings.max_file_mb} MB limit",
            )

        resume_id = uuid.uuid4()
        stored_path = await storage.save(
            storage_key=f"jobs/{job_id}/resumes/{resume_id}_{filename}",
            filename=filename,
            content_type=upload.content_type or "application/octet-stream",
            data=file_bytes,
        )

        extracted: str | None = None
        resume_status = "pending"
        error_msg: str | None = None
        try:
            _, extracted = await extract_text_async(filename, file_bytes)
        except FileParseError as exc:
            resume_status = "failed"
            error_msg = str(exc)

        resume_rows.append(
            Resume(
                id=resume_id,
                job_id=job_id,
                original_filename=filename,
                file_path=stored_path,
                file_type=ext,
                extracted_text=extracted,
                status=resume_status,
                error_message=error_msg,
            )
        )

    job_status = "failed" if all(r.status == "failed" for r in resume_rows) else "queued"
    job = AnalysisJob(
        id=job_id,
        user_id=current_user.id,
        jd_title=jd_title.strip() if jd_title and jd_title.strip() else None,
        jd_text=resolved_jd_text,
        jd_file_path=jd_file_path,
        section_weights=parsed_weights,
        status=job_status,
        total_resumes=len(resume_rows),
        completed_at=datetime.now(UTC) if job_status == "failed" else None,
    )
    db.add(job)
    db.add_all(resume_rows)
    await db.commit()

    if job_status != "failed":
        background_tasks.add_task(process_analysis_job, job_id, provider, model)

    return AnalysisCreateResponse(
        job_id=job_id,
        status=job_status,
        total_resumes=len(resume_rows),
    )


def _extract_sections_map(details: dict[str, Any] | None) -> dict[str, Any]:
    if not details:
        return {}
    if isinstance(details.get("sections"), dict):
        return details["sections"]
    return details


def _section_score_value(resume: Resume, key: str) -> float:
    if not resume.score:
        return 0.0
    return float(getattr(resume.score, f"{key}_score"))


def _build_card_sections(resume: Resume) -> dict[str, SectionCardSummary] | None:
    if not resume.score:
        return None
    details_sections = _extract_sections_map(resume.score.details)
    result: dict[str, SectionCardSummary] = {}
    for key in SECTION_KEYS:
        sec_data = details_sections.get(key, {})
        if not isinstance(sec_data, dict):
            sec_data = {}
        result[key] = SectionCardSummary(
            score=_section_score_value(resume, key),
            matched=list(sec_data.get("matched", [])),
            missing=list(sec_data.get("missing", [])),
        )
    return result


def _sort_resumes_for_ranking(resumes: list[Resume]) -> list[Resume]:
    return sorted(
        resumes,
        key=lambda r: (
            0 if r.score is not None else 1,
            -(float(r.score.overall_score) if r.score is not None else -1.0),
            r.created_at,
        ),
    )


@router.get("", response_model=AnalysisHistoryResponse)
async def list_analyses(
    current_user: Annotated[User, Depends(get_current_recruiter)],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 8,
    search: Annotated[str | None, Query(max_length=200)] = None,
    days: Annotated[int | None, Query(ge=1, le=3650)] = None,
    model: Annotated[str | None, Query(max_length=100)] = None,
) -> AnalysisHistoryResponse:
    all_jobs = list(
        await db.scalars(
            select(AnalysisJob)
            .where(AnalysisJob.user_id == current_user.id)
            .options(selectinload(AnalysisJob.resumes).selectinload(Resume.score))
            .order_by(AnalysisJob.created_at.desc())
        )
    )

    now = datetime.now(UTC)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    total_analyses = len(all_jobs)
    resumes_scored = 0
    top_scores_for_avg: list[float] = []
    this_month_count = 0

    for job in all_jobs:
        if job.created_at >= month_start:
            this_month_count += 1
        job_scores = [float(r.score.overall_score) for r in job.resumes if r.score is not None]
        resumes_scored += len(job_scores)
        if job_scores:
            top_scores_for_avg.append(max(job_scores))

    avg_top_score = (
        round(sum(top_scores_for_avg) / len(top_scores_for_avg), 2)
        if top_scores_for_avg
        else None
    )

    filtered_jobs = all_jobs
    if search and search.strip():
        needle = search.strip().lower()
        filtered_jobs = [
            j for j in filtered_jobs if j.jd_title and needle in j.jd_title.lower()
        ]
    if days is not None:
        cutoff = now - timedelta(days=days)
        filtered_jobs = [j for j in filtered_jobs if j.created_at >= cutoff]
    if model and model.strip():
        model_needle = model.strip().lower()
        filtered_jobs = [
            j
            for j in filtered_jobs
            if any(
                r.score is not None and model_needle in r.score.model_used.lower()
                for r in j.resumes
            )
        ]

    total = len(filtered_jobs)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    offset = (page - 1) * page_size
    page_jobs = filtered_jobs[offset : offset + page_size]

    items: list[AnalysisHistoryItem] = []
    for job in page_jobs:
        scored_resumes = [r for r in job.resumes if r.score is not None]
        top_resume = max(
            scored_resumes,
            key=lambda r: float(r.score.overall_score),  # type: ignore[union-attr]
            default=None,
        )
        items.append(
            AnalysisHistoryItem(
                job_id=job.id,
                jd_title=job.jd_title,
                status=job.status,
                total_resumes=job.total_resumes,
                top_score=(
                    float(top_resume.score.overall_score)
                    if top_resume and top_resume.score
                    else None
                ),
                top_verdict=top_resume.score.verdict if top_resume and top_resume.score else None,
                model_used=top_resume.score.model_used if top_resume and top_resume.score else None,
                created_at=job.created_at,
                completed_at=job.completed_at,
            )
        )

    return AnalysisHistoryResponse(
        stats=HistorySummaryStats(
            total_analyses=total_analyses,
            resumes_scored=resumes_scored,
            avg_top_score=avg_top_score,
            this_month_count=this_month_count,
        ),
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{job_id}", response_model=AnalysisJobDetailResponse)
async def get_analysis_job(
    job_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_recruiter)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AnalysisJobDetailResponse:
    job = await db.scalar(
        select(AnalysisJob)
        .where(AnalysisJob.id == job_id, AnalysisJob.user_id == current_user.id)
        .options(selectinload(AnalysisJob.resumes).selectinload(Resume.score))
    )
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis job not found",
        )

    sorted_resumes = _sort_resumes_for_ranking(list(job.resumes))
    done_count = sum(1 for r in sorted_resumes if r.status == "done")
    processing_count = sum(1 for r in sorted_resumes if r.status == "processing")
    pending_count = sum(1 for r in sorted_resumes if r.status in ("pending", "queued"))
    failed_count = sum(1 for r in sorted_resumes if r.status == "failed")
    total_count = job.total_resumes or len(sorted_resumes)
    finished_count = done_count + failed_count
    progress_percent = int(round((finished_count / total_count) * 100)) if total_count > 0 else 0

    scored_values = [float(r.score.overall_score) for r in sorted_resumes if r.score is not None]
    strong_count = sum(
        1 for r in sorted_resumes if r.score is not None and r.score.verdict == "strong"
    )
    moderate_count = sum(
        1 for r in sorted_resumes if r.score is not None and r.score.verdict == "moderate"
    )
    weak_count = sum(
        1 for r in sorted_resumes if r.score is not None and r.score.verdict == "weak"
    )

    cards: list[ResumeCardItem] = []
    rank_counter = 0
    model_used: str | None = None

    for resume in sorted_resumes:
        rank: int | None = None
        if resume.score is not None:
            rank_counter += 1
            rank = rank_counter
            if model_used is None:
                model_used = resume.score.model_used

        cards.append(
            ResumeCardItem(
                resume_id=resume.id,
                rank=rank,
                original_filename=resume.original_filename,
                candidate_name=resume.score.candidate_name if resume.score else None,
                status=resume.status,
                error_message=resume.error_message,
                overall_score=float(resume.score.overall_score) if resume.score else None,
                verdict=resume.score.verdict if resume.score else None,
                model_used=resume.score.model_used if resume.score else None,
                sections=_build_card_sections(resume),
                created_at=resume.created_at,
            )
        )

    return AnalysisJobDetailResponse(
        job_id=job.id,
        jd_title=job.jd_title,
        status=job.status,
        total_resumes=total_count,
        section_weights=job.section_weights or DEFAULT_WEIGHTS,
        model_used=model_used,
        created_at=job.created_at,
        completed_at=job.completed_at,
        progress=JobProgressStats(
            done_count=done_count,
            processing_count=processing_count,
            pending_count=pending_count,
            failed_count=failed_count,
            has_partial_failures=(done_count > 0 and failed_count > 0),
            progress_percent=progress_percent,
            top_score=max(scored_values) if scored_values else None,
            strong_count=strong_count,
            moderate_count=moderate_count,
            weak_count=weak_count,
        ),
        resumes=cards,
    )


@router.get("/{job_id}/resumes/{resume_id}", response_model=ResumeDetailResponse)
async def get_resume_detail(
    job_id: uuid.UUID,
    resume_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_current_recruiter)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ResumeDetailResponse:
    job = await db.scalar(
        select(AnalysisJob)
        .where(AnalysisJob.id == job_id, AnalysisJob.user_id == current_user.id)
        .options(selectinload(AnalysisJob.resumes).selectinload(Resume.score))
    )
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis job not found",
        )

    sorted_resumes = _sort_resumes_for_ranking(list(job.resumes))
    target_resume: Resume | None = None
    target_rank: int | None = None
    rank_counter = 0

    for item in sorted_resumes:
        current_rank: int | None = None
        if item.score is not None:
            rank_counter += 1
            current_rank = rank_counter
        if item.id == resume_id:
            target_resume = item
            target_rank = current_rank
            break

    if not target_resume:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resume not found in this analysis job",
        )

    sections_detail: dict[str, SectionDetailItem] | None = None
    strengths: list[str] = []
    gaps: list[str] = []
    recommendations: list[str] = []
    report_text: str | None = None

    if target_resume.score is not None:
        weights = normalize_weights(job.section_weights)
        details_dict: dict[str, Any] = target_resume.score.details or {}
        raw_sections = _extract_sections_map(details_dict)
        sections_detail = {}

        for key in SECTION_KEYS:
            score_val = _section_score_value(target_resume, key)
            weight_val = round(weights[key], 2)
            sec_data = raw_sections.get(key, {})
            if not isinstance(sec_data, dict):
                sec_data = {}
            sections_detail[key] = SectionDetailItem(
                score=score_val,
                weight=weight_val,
                weighted_points=round((score_val * weight_val) / 100.0, 2),
                matched=list(sec_data.get("matched", [])),
                missing=list(sec_data.get("missing", [])),
                reasoning=str(sec_data.get("reasoning", "")),
            )

        strengths = list(details_dict.get("strengths", []))
        gaps = list(details_dict.get("gaps", []))
        recommendations = list(details_dict.get("recommendations", []))
        report_text = details_dict.get("report_text")

    return ResumeDetailResponse(
        resume_id=target_resume.id,
        job_id=job.id,
        jd_title=job.jd_title,
        original_filename=target_resume.original_filename,
        file_type=target_resume.file_type,
        status=target_resume.status,
        error_message=target_resume.error_message,
        candidate_name=target_resume.score.candidate_name if target_resume.score else None,
        rank=target_rank,
        total_resumes=job.total_resumes or len(sorted_resumes),
        overall_score=(
            float(target_resume.score.overall_score) if target_resume.score else None
        ),
        verdict=target_resume.score.verdict if target_resume.score else None,
        model_used=target_resume.score.model_used if target_resume.score else None,
        summary=target_resume.score.summary if target_resume.score else None,
        report_text=report_text,
        extracted_text=target_resume.extracted_text,
        sections=sections_detail,
        strengths=strengths,
        gaps=gaps,
        recommendations=recommendations,
        created_at=target_resume.created_at,
    )